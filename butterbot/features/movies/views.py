"""The /movie add picker (V2), the movie card and the /movie list screen."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Color, clip
from butterbot.core.layout import OwnedLayout
from butterbot.core.notice import Notice
from butterbot.core.replies import refuse
from butterbot.features.movies.api import (
    Movie,
    MovieNotFound,
    MoviesError,
    MoviesNotConfigured,
    SearchResult,
)
from butterbot.features.movies.repository import SavedMovie

PICKER_TIMEOUT = 180
PER_PAGE = 5


def error_text(error: MoviesError, query: str = "") -> str:
    """What a player is told when OMDb can't help."""
    if isinstance(error, MoviesNotConfigured):
        return "Movie search isn't set up on this bot yet."
    if isinstance(error, MovieNotFound):
        return f"No movies found for **{query}**." if query else "Movie not found."
    reason = str(error).lower()
    if "limit" in reason:
        return "The bot has used up today's movie searches. Try again tomorrow."
    if "key" in reason:
        return (
            "Movie search is set up with an invalid key. Ask the bot owner to fix it."
        )
    return "The movie database isn't responding. Try again later."


def results_items(query: str, results: list[SearchResult]) -> list[discord.ui.Item]:
    lines = [f"`{i}.` **{r.title}** ({r.year})" for i, r in enumerate(results, 1)]
    return [
        layout.heading(f"🎬 Results for “{clip(query, 80)}”"),
        layout.text("\n".join(lines)),
    ]


def movie_items(movie: Movie, status: Notice | None = None) -> list[discord.ui.Item]:
    """A movie's card: title and facts beside its poster, the plot, then who
    made it and who's in it, and what Save did."""
    facts = " • ".join(x for x in (movie.year, movie.runtime, movie.genre) if x)
    head = f"## 🎬 {movie.title}" + (f"\n-# {facts}" if facts else "")
    items = [
        layout.section(head, discord.ui.Thumbnail(movie.poster))
        if movie.poster
        else layout.text(head),
        layout.text(clip(movie.plot or "No plot available.", 1000)),
    ]
    made = []
    if movie.rating:
        made.append(f"⭐ IMDb **{movie.rating}/10**")
    if movie.director:
        made.append(f"🎥 {clip(movie.director, 300)}")
    if made:
        items.append(layout.text(" • ".join(made)))
    if movie.actors:
        items.append(layout.small(f"🎭 Starring {clip(movie.actors, 500)}"))
    if status:
        items.append(layout.text(status.text))
    return items


class MoviePicker(OwnedLayout):
    """/movie add: the results with a menu, then the picked movie's card with
    Save, Back and IMDb under it, all on one message. Only the person who
    searched can use it."""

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
        self.query, self.results = query, results
        self.details, self.save = details, save
        self.movie: Movie | None = None
        self.saved = False
        self.status: Notice | None = None

    def draw(self) -> None:
        if self.movie is None:
            select = discord.ui.Select(
                placeholder="Pick a movie for its details",
                options=[
                    discord.SelectOption(
                        label=clip(f"{r.title} ({r.year})", 100), value=r.imdb_id
                    )
                    for r in self.results[:25]
                ],
            )
            select.callback = self._picked
            # The menu picks what the card shows: inside it.
            self.add_item(
                layout.card(
                    *results_items(self.query, self.results), layout.row(select)
                )
            )
            return
        movie, status = self.movie, self.status
        color = status.color if status else Color.INFO
        self.add_item(layout.card(*movie_items(movie, status), color=color))
        save = layout.button(
            "Saved" if self.saved else "Save to server list",
            None if self.saved else self._save,
            emoji="✅" if self.saved else "💾",
            style=discord.ButtonStyle.success,
        )
        back = layout.button("Back to results", self._back, emoji="🔙")
        link = discord.ui.Button(label="IMDb", url=movie.link)
        self.add_item(layout.row(save, back, link))

    async def _picked(self, interaction: discord.Interaction) -> None:
        imdb_id = interaction.data["values"][0]
        await interaction.response.defer()  # OMDb can take a few seconds
        try:
            movie = await self.details(imdb_id)
        except MoviesError as e:
            await refuse(interaction, f"Couldn't load that movie. {error_text(e)}")
            return
        self.movie, self.saved, self.status = movie, False, None
        await self.show(interaction)

    async def _save(self, interaction: discord.Interaction) -> None:
        movie = self.movie
        if movie is None:
            return
        added = await self.save(interaction, movie)
        self.status = (
            Notice.success(f"Saved by {interaction.user.mention}")
            if added
            else Notice.info("ℹ️ Already on this server's list")
        )
        self.saved = True
        await self.show(interaction)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.movie, self.status = None, None
        await self.show(interaction)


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
