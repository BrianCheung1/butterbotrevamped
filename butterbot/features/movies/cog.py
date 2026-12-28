"""/movie board: each server's movie board, where anyone adds and rates
movies, and whoever added one (or a mod) marks it watched (decision 0012)."""

from functools import partial

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.layout import OwnedLayout
from butterbot.core.logger import setup_logger
from butterbot.core.lookup import LOOKUP_ERRORS, find_channel
from butterbot.core.replies import refuse
from butterbot.features.movies.api import OmdbClient
from butterbot.features.movies.repository import MovieRepository
from butterbot.features.movies.views import (
    AddMovieModal,
    BoardActions,
    MovieBoard,
    MovieHub,
    MoviePicker,
    TonightPick,
    to_watch,
)

logger = setup_logger("Movies")


class Movies(commands.Cog):
    group = app_commands.Group(
        name="movie",
        description="The server's list of movies to watch",
        guild_only=True,
    )

    def __init__(self, bot) -> None:
        self.bot = bot
        self.api = OmdbClient()
        self.repo = MovieRepository(bot.database)
        self.actions = BoardActions(
            open=self._open, tonight=self._tonight, add=self._ask_add, full=self._full
        )
        self._stale: set[int] = set()  # servers whose board needs a redraw
        self._redrawing: set[int] = set()
        # (server, person) -> their latest private panel from the board
        self._open_panels: dict[tuple[int, int], OwnedLayout] = {}

    async def cog_load(self) -> None:
        if not self.api.configured:
            logger.warning("OMDBAPI_KEY is not set; adding movies will say so.")
        self.bot.add_view(MovieBoard(self.actions))  # old boards keep working

    async def cog_unload(self) -> None:
        await self.api.close()

    # ---------------- adding ----------------

    async def _save(self, interaction: discord.Interaction, movie) -> bool:
        added = await self.repo.add(
            interaction.guild_id,
            movie,
            interaction.user.id,
            interaction.user.display_name,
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
        pick from and save, privately (with Search again)."""
        await interaction.response.defer(ephemeral=True, thinking=True)
        picker = MoviePicker(
            interaction.user.id, self.api.find, self.api.details, self._save
        )
        await picker.search(title)
        await self._private(interaction, picker)

    async def _private(self, interaction: discord.Interaction, panel) -> None:
        """Open someone's private panel from the board, deleting the one they
        opened before, so a few clicks on the board leave one panel, not a
        pile. (Discord can't answer a click by editing an older private
        message, but it can delete one for 15 minutes.)"""
        key = (interaction.guild_id, interaction.user.id)
        old = self._open_panels.get(key)
        await panel.open(interaction, ephemeral=True)
        self._open_panels[key] = panel
        if old is not None and old is not panel:
            old.stop()
            try:
                await old.origin.delete_original_response()
            except (discord.HTTPException, AttributeError):
                pass  # dismissed, or older than 15 minutes

    # ---------------- the board ----------------

    def _board(self, guild_id: int, movies) -> MovieBoard:
        guild = self.bot.get_guild(guild_id)
        return MovieBoard(self.actions, guild.name if guild else "This server", movies)

    @group.command(
        name="board",
        description="Post the server's movie board here (it moves if posted before).",
    )
    @app_commands.check(is_owner_or_mod_check)
    async def board(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        movies = await self.repo.for_guild(guild_id)
        board = MovieBoard(self.actions, interaction.guild.name, movies)
        await interaction.response.send_message(view=board)
        sent = await interaction.original_response()
        old = await self.repo.board(guild_id)
        await self.repo.set_board(guild_id, interaction.channel_id, sent.id)
        if old is not None and old[1] != sent.id:
            try:  # one board a server: the old one goes
                channel = await find_channel(self.bot, old[0])
                await channel.get_partial_message(old[1]).delete()
            except LOOKUP_ERRORS:
                pass
        logger.info(f"[MOVIE] {interaction.user.id} posted the board in {guild_id}")

    async def refresh(self, guild_id: int) -> None:
        """Redraw the server's board with the latest list. One redraw at a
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
        if (where := await self.repo.board(guild_id)) is None:
            return
        channel_id, message_id = where
        board = self._board(guild_id, await self.repo.for_guild(guild_id))
        try:
            channel = await find_channel(self.bot, channel_id)
            await channel.get_partial_message(message_id).edit(view=board)
        except discord.NotFound:  # the board or its channel was deleted
            await self.repo.set_board(guild_id, None, None)
        except LOOKUP_ERRORS as e:
            logger.warning(f"Movie board in {guild_id} can't update: {e}")

    # ---------------- the board's controls ----------------

    def _hub(self, interaction: discord.Interaction, movies) -> MovieHub:
        return MovieHub(
            self.repo,
            self.api.details,
            movies,
            interaction,
            on_change=partial(self.refresh, interaction.guild_id),
        )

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
        hub = self._hub(interaction, movies)
        await hub.load(imdb_id)
        await self._private(interaction, hub)

    async def _full(self, interaction: discord.Interaction) -> None:
        movies = await self.repo.for_guild(interaction.guild_id)
        await self._private(interaction, self._hub(interaction, movies))

    async def _tonight(self, interaction: discord.Interaction) -> None:
        waiting = to_watch(await self.repo.for_guild(interaction.guild_id))
        if not waiting:
            await refuse(
                interaction, "Nothing left to watch. Press **Add a movie** first."
            )
            return
        await TonightPick(interaction.user.id, waiting).open(interaction)

    async def _ask_add(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(AddMovieModal(self._search))


async def setup(bot) -> None:
    await bot.add_cog(Movies(bot))
