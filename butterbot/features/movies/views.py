"""The /movie add picker, the movie card and the /movie list screen."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Color, clip, make
from butterbot.core.notice import Notice
from butterbot.core.replies import refuse
from butterbot.core.views import OwnedView
from butterbot.features.movies.api import Movie, MoviesError, SearchResult
from butterbot.features.movies.repository import SavedMovie

PICKER_TIMEOUT = 180
PER_PAGE = 5


def results_embed(query: str, results: list[SearchResult]) -> discord.Embed:
    lines = [f"`{i}.` **{r.title}** ({r.year})" for i, r in enumerate(results, 1)]
    return make(
        f"🎬 Results for “{clip(query, 80)}”",
        description="\n".join(lines) + "\n\nPick one below to see details.",
        color=Color.INFO,
    )


def movie_embed(movie: Movie, status: Notice | None = None) -> discord.Embed:
    facts = " • ".join(x for x in (movie.year, movie.runtime, movie.genre) if x)
    embed = make(
        f"🎬 {movie.title}",
        description=(f"-# {facts}\n\n" if facts else "")
        + clip(movie.plot or "No plot available.", 1000),
        color=status.color if status else Color.INFO,
        url=movie.link,
    )
    if movie.rating:
        embed.add_field(name="⭐ IMDb", value=f"{movie.rating}/10")
    if movie.director:
        embed.add_field(name="🎥 Director", value=clip(movie.director, 1024))
    if movie.actors:
        embed.add_field(
            name="🎭 Starring", value=clip(movie.actors, 1024), inline=False
        )
    if status:
        embed.add_field(name="Status", value=status.text, inline=False)
    if movie.poster:
        embed.set_thumbnail(url=movie.poster)
    return embed


class PickerView(OwnedView):
    """Results dropdown → movie card with Save / Back, all in one message.
    Only the person who searched can use it."""

    def __init__(
        self,
        owner_id: int,
        query: str,
        results: list[SearchResult],
        details: Callable[[str], Awaitable[Movie]],
        save: Callable[[discord.Interaction, Movie], Awaitable[bool]],
    ) -> None:
        super().__init__(
            owner_id,
            hint="Run `/movie add` to search for your own movie.",
            timeout=PICKER_TIMEOUT,
        )
        self.owner_id = owner_id
        self.query = query
        self.results = results
        self.details = details
        self.save = save
        self.movie: Movie | None = None
        self.message: discord.Message | None = None
        self.show_results()

    def show_results(self) -> None:
        self.movie = None
        self.clear_items()
        select = discord.ui.Select(
            placeholder="Choose a movie",
            options=[
                discord.SelectOption(
                    label=clip(f"{r.title} ({r.year})", 100), value=r.imdb_id
                )
                for r in self.results[:25]
            ],
        )
        select.callback = self._picked
        self.add_item(select)

    def show_movie(self, movie: Movie, saved: bool = False) -> None:
        self.movie = movie
        self.clear_items()
        save = discord.ui.Button(
            label="Saved" if saved else "Save to server list",
            emoji="✅" if saved else "💾",
            style=discord.ButtonStyle.success,
            disabled=saved,
        )
        save.callback = self._save
        back = discord.ui.Button(
            label="Back to results", emoji="🔙", style=discord.ButtonStyle.secondary
        )
        back.callback = self._back
        self.add_item(save)
        self.add_item(back)
        self.add_item(
            discord.ui.Button(
                label="IMDb", url=movie.link, style=discord.ButtonStyle.link
            )
        )

    async def _picked(self, interaction: discord.Interaction) -> None:
        imdb_id = interaction.data["values"][0]
        try:
            movie = await self.details(imdb_id)
        except MoviesError as e:
            await refuse(interaction, f"Couldn't load that movie: {e}")
            return
        self.show_movie(movie)
        await interaction.response.edit_message(embed=movie_embed(movie), view=self)

    async def _save(self, interaction: discord.Interaction) -> None:
        movie = self.movie
        if movie is None:
            return
        added = await self.save(interaction, movie)
        status = (
            Notice.success(f"Saved by {interaction.user.mention}")
            if added
            else Notice.info("ℹ️ Already on this server's list")
        )
        self.show_movie(movie, saved=True)
        await interaction.response.edit_message(
            embed=movie_embed(movie, status), view=self
        )

    async def _back(self, interaction: discord.Interaction) -> None:
        self.show_results()
        await interaction.response.edit_message(
            embed=results_embed(self.query, self.results), view=self
        )


def _added(saved: SavedMovie) -> str:
    if not saved.added_at:
        return ""
    try:
        moment = datetime.fromisoformat(saved.added_at).replace(tzinfo=UTC)
    except ValueError:
        return ""
    return f" {embeds.relative(moment)}"


class MovieListScreen(layout.PagedList):
    """/movie list in pages of five, for the person who asked."""

    def __init__(self, movies: list[SavedMovie], guild_name: str, interaction) -> None:
        super().__init__(
            interaction.user.id,
            movies,
            PER_PAGE,
            hint="Run `/movie list` to get your own.",
            origin=interaction,
        )
        self.guild_name = guild_name

    def page_items(self, rows: list[SavedMovie], start: int) -> list[discord.ui.Item]:
        lines = [
            f"`{i}.` **[{m.title}]({m.imdb_link})**\n"
            f"-# added by {m.added_by_name}{_added(m)}"
            for i, m in enumerate(rows, start + 1)
        ]
        return [
            layout.heading(f"🍿 {self.guild_name}'s movie list"),
            layout.text(
                "\n".join(lines) or "No movies yet. Add one with `/movie add`."
            ),
            self.footer(embeds.plural(len(self.rows), "movie")),
        ]
