"""/movies: each server's movie board, where anyone adds and rates
movies, and whoever added one (or a mod) marks it watched (decision 0012)."""

import asyncio
from functools import partial

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import background
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.logger import setup_logger
from butterbot.core.lookup import LOOKUP_ERRORS, find_channel
from butterbot.core.replies import NO_PINGS, refuse
from butterbot.features.movies.api import OmdbClient
from butterbot.features.movies.repository import MovieRepository
from butterbot.features.movies.views import (
    AddMovieModal,
    BoardActions,
    MovieBoard,
    MovieHub,
    MoviePicker,
    TonightPick,
    fit_pages,
    to_watch,
)

logger = setup_logger("Movies")
BOARDS_PER_SERVER = 10  # each change redraws every board in the server


class Movies(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.api = OmdbClient()
        self.repo = MovieRepository(bot.database)
        self.actions = BoardActions(
            open=self._open,
            tonight=self._tonight,
            add=self._ask_add,
            full=self._full,
            turn=self._turn,
        )
        self._stale: set[int] = set()  # servers whose board needs a redraw
        self._redrawing: set[int] = set()
        self._started = False
        self._turning: dict[int, asyncio.Lock] = {}  # a board's page turns
        # each person's copy's pages, so Home from a search finds them again
        self._seen: dict[tuple[int, int], dict[str, int]] = {}
        self._tasks: set = set()

    async def cog_load(self) -> None:
        if not self.api.configured:
            logger.warning("OMDBAPI_KEY is not set; adding movies will say so.")
        await self.repo.adopt_old_board()  # the one board from before 1.118.0
        self.bot.add_view(MovieBoard(self.actions))  # old boards keep working

    async def cog_unload(self) -> None:
        for task in self._tasks:
            task.cancel()
        await self.api.close()

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if self._started:
            return  # on_ready fires again on reconnects
        self._started = True
        task = background.run(self._redraw_boards(), "Movie boards redraw")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _redraw_boards(self) -> None:
        """Every posted board drawn once at startup, so a new version's look
        shows before anyone changes the list."""
        for guild_id in sorted({b.guild_id for b in await self.repo.boards()}):
            await self.refresh(guild_id)

    # ---------------- adding ----------------

    async def _save(
        self, interaction: discord.Interaction, movie, note: str | None
    ) -> bool:
        added = await self.repo.add(
            interaction.guild_id,
            movie,
            interaction.user.id,
            interaction.user.display_name,
            note,
        )
        if added:
            logger.info(
                f"[MOVIE] {interaction.user.id} added {movie.title} "
                f"({movie.imdb_id}) in {interaction.guild_id}"
            )
            await self.refresh(interaction.guild_id)
        return added

    async def _search(self, interaction: discord.Interaction, title: str) -> None:
        """The Add a movie form was sent: search OMDb and show the results to
        pick from and save, privately (with Search again). Like the movie
        cards, it replaces the person's last one (views.PrivatePanels)."""
        await interaction.response.defer(ephemeral=True, thinking=True)
        picker = MoviePicker(
            interaction.user.id,
            self.api.find,
            self.api.details,
            self._save,
            self._list_here,
        )
        await picker.search(title)
        await picker.open(interaction, ephemeral=True)

    # ---------------- the board ----------------

    def _board(self, guild_id: int, movies, pages=None) -> MovieBoard:
        guild = self.bot.get_guild(guild_id)
        name = guild.name if guild else "This server"
        return MovieBoard(self.actions, name, movies, pages)

    @app_commands.command(
        name="movies",
        description="Post the server's movie board here: yours to page (your old one goes).",
    )
    @app_commands.guild_only()
    async def board(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        boards = await self.repo.boards(guild_id)
        mine = any(b.owner_id == interaction.user.id for b in boards)
        if len(boards) >= BOARDS_PER_SERVER and not mine:
            await refuse(
                interaction,
                f"This server has {BOARDS_PER_SERVER} movie boards already. Use one "
                "of them: any board opens your own copy.",
            )
            return
        movies = await self.repo.for_guild(guild_id)
        board = MovieBoard(self.actions, interaction.guild.name, movies)
        await interaction.response.send_message(view=board)
        sent = await interaction.original_response()
        replaced = await self.repo.add_board(
            guild_id,
            interaction.channel_id,
            sent.id,
            interaction.user.id,
            replaces_old=is_owner_or_mod_check(interaction),
        )
        for old in replaced:  # one board a person: their old one goes
            try:
                channel = await find_channel(self.bot, old.channel_id)
                await channel.get_partial_message(old.message_id).delete()
            except LOOKUP_ERRORS:
                pass
        logger.info(f"[MOVIE] {interaction.user.id} posted the board in {guild_id}")

    async def refresh(self, guild_id: int) -> None:
        """Redraw each of the server's boards with the latest list. One redraw at a
        time: a change during one makes it go round once more, so the board
        never ends on older numbers."""
        self._stale.add(guild_id)
        if guild_id in self._redrawing:
            return
        self._redrawing.add(guild_id)
        try:
            while guild_id in self._stale:
                self._stale.discard(guild_id)
                await self._redraw(guild_id)
        finally:
            self._redrawing.discard(guild_id)

    async def _redraw(self, guild_id: int) -> None:
        movies = await self.repo.for_guild(guild_id)
        for where in await self.repo.boards(guild_id):
            board = self._board(guild_id, movies, where.pages)
            try:
                channel = await find_channel(self.bot, where.channel_id)
                await channel.get_partial_message(where.message_id).edit(
                    view=board, allowed_mentions=NO_PINGS
                )
            except (discord.NotFound, discord.Forbidden):  # deleted, or can't
                await self.repo.drop_board(where.message_id)  # be reached
            except LOOKUP_ERRORS as e:
                logger.warning(f"Movie board in {guild_id} can't update: {e}")

    # ---------------- the board's controls ----------------

    def _hub(self, interaction: discord.Interaction, movies, pages=None) -> MovieHub:
        """Someone's own copy of the board, on `pages` or where they left
        their last copy."""
        seen = (interaction.guild_id, interaction.user.id)
        hub = MovieHub(
            self.repo,
            self.api.details,
            movies,
            interaction,
            self.actions,
            on_change=partial(self.refresh, interaction.guild_id),
            on_turn=partial(self._seen.__setitem__, seen),
        )
        hub.pages = fit_pages(movies, pages or self._seen.get(seen))
        self._seen[seen] = hub.pages
        return hub

    async def _pages_of(self, interaction: discord.Interaction) -> dict | None:
        """The pages of the board a click came from, if it's a saved board."""
        if interaction.message is None:
            return None
        where = await self.repo.board_at(interaction.message.id)
        return where.pages if where else None

    async def _open(self, interaction: discord.Interaction, imdb_id: str) -> None:
        """Open a movie's card, privately."""
        movies = await self.repo.for_guild(interaction.guild_id)
        saved = next((m for m in movies if m.imdb_id == imdb_id), None)
        if saved is None:
            await refuse(interaction, "That movie was removed from the list.")
            await self.refresh(interaction.guild_id)
            return
        if saved.details is None:  # loaded from OMDb once: can be slow
            await interaction.response.defer(ephemeral=True, thinking=True)
        hub = self._hub(interaction, movies, await self._pages_of(interaction))
        await hub.load(imdb_id)
        await hub.open(interaction, ephemeral=True)

    async def _list_here(self, interaction: discord.Interaction) -> None:
        """A search's Home: their copy of the board, on the search's message."""
        movies = await self.repo.for_guild(interaction.guild_id)
        await self._hub(interaction, movies).show(interaction)

    async def _full(self, interaction: discord.Interaction) -> None:
        movies = await self.repo.for_guild(interaction.guild_id)
        await self._hub(interaction, movies).open(interaction, ephemeral=True)

    async def _turn(
        self, interaction: discord.Interaction, tab: str, step: int
    ) -> None:
        """Previous or Next under a board section. Whoever posted the board
        turns it; anyone else gets their own copy, that section a page on."""
        lock = self._turning.setdefault(interaction.message.id, asyncio.Lock())
        async with lock:  # two quick presses turn two pages
            movies = await self.repo.for_guild(interaction.guild_id)
            where = await self.repo.board_at(interaction.message.id)
            pages = fit_pages(movies, where.pages if where else None)  # as shown
            pages[tab] += step
            pages = fit_pages(movies, pages)
            if where is None or where.owner_id != interaction.user.id:
                hub = self._hub(interaction, movies, pages)
                await hub.open(interaction, ephemeral=True)
                return
            await self.repo.set_pages(where.message_id, pages)
            board = self._board(interaction.guild_id, movies, pages)
            await interaction.response.edit_message(view=board)  # this board only
        if interaction.guild_id in self._redrawing:  # one may have read old pages
            self._stale.add(interaction.guild_id)

    async def _tonight(self, interaction: discord.Interaction) -> None:
        movies = await self.repo.for_guild(interaction.guild_id)
        waiting = to_watch(movies)  # not watched and not on now
        if not waiting:
            on_now = any(m.watching for m in movies)
            await refuse(
                interaction,
                "Everything left is on now. Add another with **Add a movie**."
                if on_now
                else "Nothing left to watch. Press **Add a movie** first.",
            )
            return
        await TonightPick(interaction.user.id, waiting).open(interaction)

    async def _ask_add(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(AddMovieModal(self._search))


async def setup(bot) -> None:
    await bot.add_cog(Movies(bot))
