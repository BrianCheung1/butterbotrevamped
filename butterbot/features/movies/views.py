"""The /movie add picker (V2), the movie card and the /movie list hub:
To watch and Watched tabs, each movie's card (mark it watched, rate it,
remove it) and Pick for tonight (decision 0012)."""

import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, time

import discord

from butterbot.core import embeds, layout
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.clock import parse_stored_time, utcnow
from butterbot.core.embeds import Color, clip
from butterbot.core.layout import OwnedLayout
from butterbot.core.notice import Notice
from butterbot.core.pagination import page_buttons, page_count
from butterbot.core.replies import refuse
from butterbot.core.views import UNTIL_RESTART, tab_button
from butterbot.features.economy.views import FORM_TIMEOUT
from butterbot.features.movies.api import (
    Movie,
    MovieNotFound,
    MoviesError,
    MoviesNotConfigured,
    SearchResult,
)
from butterbot.features.movies.repository import MovieRepository, Rating, SavedMovie

PICKER_TIMEOUT = 180
PER_PAGE = 10
SHOWN_RATINGS = 15  # names on a card; the rest are counted
TO_WATCH, WATCHED = "to_watch", "watched"
TABS = {TO_WATCH: ("To watch", "🍿"), WATCHED: ("Watched", "✅")}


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
        layout.top(head, movie.poster, f"{movie.title} poster"),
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
        self.rolled = False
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
        return f" {embeds.relative(parse_stored_time(saved.added_at))}"
    except ValueError:
        return ""


def score_text(saved: SavedMovie) -> str:
    """The server's average: "⭐ 8.4 (5 ratings)", or "" with none."""
    if not saved.ratings:
        return ""
    return f"⭐ {saved.average:.1f} ({embeds.plural(saved.ratings, 'rating')})"


def list_line(n: int, saved: SavedMovie) -> str:
    year = f" ({saved.details.year})" if saved.details and saved.details.year else ""
    title = f"`{n}.` **[{saved.title}]({saved.imdb_link})**{year}"
    if saved.watched_at is None:
        return f"{title}\n-# added by {saved.added_by_name}{_added(saved)}"
    score = score_text(saved)
    return (
        f"{title}{f' • {score}' if score else ''}\n"
        f"-# watched {embeds.date(saved.watched_at)}"
    )


def ratings_block(ratings: list[Rating], viewer_id: int) -> str:
    """Everyone's score, highest first, yours marked."""
    if not ratings:
        return "No ratings yet. Rate it below."
    average = sum(r.score for r in ratings) / len(ratings)
    lines = [
        f"**Ratings** • ⭐ {average:.1f} from {embeds.plural(len(ratings), 'rating')}"
    ]
    for r in ratings[:SHOWN_RATINGS]:
        you = " (you)" if r.user_id == viewer_id else ""
        lines.append(f"{embeds.pill(f'{r.score}/10')} {r.user_name}{you}")
    if len(ratings) > SHOWN_RATINGS:
        lines.append(f"-# and {len(ratings) - SHOWN_RATINGS} more")
    return "\n".join(lines)


def saved_items(
    saved: SavedMovie,
    ratings: list[Rating],
    viewer_id: int,
    status: Notice | None = None,
) -> list[discord.ui.Item]:
    """A saved movie's card: its details, who added it, when it was watched
    and everyone's ratings."""
    details = saved.details or Movie(
        saved.imdb_id, saved.title, None, None, None, None, None, None, None, None
    )
    items = movie_items(details)
    facts = [f"📋 Added by **{saved.added_by_name}**{_added(saved)}"]
    if saved.watched_at is None:
        facts.append("🍿 Not watched yet")
    else:
        facts.append(
            f"✅ Watched {embeds.date(saved.watched_at)}"
            f" • marked by {saved.watched_by_name}"
        )
    items += [layout.divider(), layout.text("\n".join(facts))]
    if saved.watched_at is not None:
        items.append(layout.text(ratings_block(ratings, viewer_id)))
    if status:
        items.append(layout.text(status.text))
    return items


def watched_day(typed: str, today: datetime) -> datetime:
    """The day typed in the Change date form (2026-12-25), at noon UTC so it
    reads as that day in every time zone. ValueError says what's wrong."""
    try:
        day = datetime.strptime(typed.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Write the date like 2026-12-25.") from None
    if day > today.date():
        raise ValueError("That day hasn't happened yet.")
    return datetime.combine(day, time(12), tzinfo=UTC)


class WatchedDateModal(discord.ui.Modal):
    """Change date: the day a movie was watched."""

    def __init__(self, hub: "MovieHub", saved: SavedMovie) -> None:
        super().__init__(title=clip(f"When did you watch {saved.title}?", 45),
                         timeout=FORM_TIMEOUT)  # fmt: skip
        self.hub = hub
        today = utcnow().strftime("%Y-%m-%d")
        self.day = discord.ui.TextInput(placeholder=today, max_length=10, min_length=10)
        self.add_item(
            discord.ui.Label(
                text="Day watched",
                description=f"Year-month-day, like {today} (today)",
                component=self.day,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.hub.change_date(interaction, self.day.value)


class MovieHub(OwnedLayout):
    """/movie list: the server's movies in To watch and Watched tabs, ten a
    page, with a menu inside the card to open one. A movie's card can be
    marked watched (anyone), have its date changed or be unmarked (whoever
    marked it, or a mod), rated 1-10 (once watched) and removed (whoever
    added it, or a mod). Pick for tonight opens a random movie to watch,
    with Reroll."""

    def __init__(
        self,
        repo: MovieRepository,
        details: Callable[[str], Awaitable[Movie]],
        movies: list[SavedMovie],
        interaction: discord.Interaction,
    ) -> None:
        super().__init__(
            interaction.user.id,
            hint="Run `/movie list` to open your own.",
            timeout=UNTIL_RESTART,
            origin=interaction,
        )
        self.repo, self.details = repo, details
        self.guild_id = interaction.guild_id
        self.guild_name = interaction.guild.name
        self.movies = movies
        self.tab, self.page = TO_WATCH, 0
        self.open_movie: SavedMovie | None = None
        self.ratings: list[Rating] = []
        self.rolled = False  # opened by Pick for tonight: Reroll instead of a list
        self.removing = False  # Remove pressed once: asks to press again
        self.status: Notice | None = None

    # ---------------- what's shown ----------------

    def rows(self, tab: str | None = None) -> list[SavedMovie]:
        tab = tab or self.tab
        if tab == TO_WATCH:
            return [m for m in self.movies if m.watched_at is None]
        return sorted(
            (m for m in self.movies if m.watched_at is not None),
            key=lambda m: m.watched_at,
            reverse=True,
        )

    @property
    def pages(self) -> int:
        return page_count(len(self.rows()), PER_PAGE)

    def draw(self) -> None:
        if self.open_movie is not None:
            self._draw_card(self.open_movie)
        else:
            self._draw_list()

    def _draw_list(self) -> None:
        rows = self.rows()
        self.page = min(self.page, self.pages - 1) if rows else 0
        start = self.page * PER_PAGE
        shown = rows[start : start + PER_PAGE]
        name, icon = TABS[self.tab]
        items = [
            layout.heading(f"🎬 {self.guild_name}'s movies"),
            layout.small(f"{icon} {name}"),
        ]
        if shown:
            items.append(
                layout.text(
                    "\n".join(list_line(n, m) for n, m in enumerate(shown, start + 1))
                )
            )
            select = discord.ui.Select(
                placeholder="Open a movie",
                options=[
                    discord.SelectOption(label=clip(m.title, 100), value=m.imdb_id)
                    for m in shown
                ],
            )
            select.callback = self._picked
            items.append(layout.row(select))
        elif self.tab == TO_WATCH:
            items.append(
                layout.text("Nothing to watch yet. Add one with `/movie add`.")
            )
        else:
            items.append(
                layout.text("Nothing watched yet. Open a movie and press **Watched**.")
            )
        if self.status:
            items.append(layout.text(self.status.text))
        parts = [embeds.plural(len(rows), "movie")]
        if self.pages > 1:
            parts.insert(0, f"Page {self.page + 1}/{self.pages}")
        items.append(layout.small(" • ".join(parts)))
        self.add_item(layout.card(*items))

        tabs = [
            tab_button(f"{label} ({len(self.rows(key))})", icon, key == self.tab,
                       self._tab(key))
            for key, (label, icon) in TABS.items()
        ]  # fmt: skip
        tonight = layout.button(
            "Pick for tonight",
            self._roll if self.rows(TO_WATCH) else None,
            emoji="🎲",
            style=discord.ButtonStyle.success,
        )
        self.add_item(layout.row(*tabs, tonight))
        if self.pages > 1:
            self.add_item(layout.row(*page_buttons(self.page, self.pages, self._turn)))

    def _draw_card(self, saved: SavedMovie) -> None:
        status = self.status
        items = saved_items(saved, self.ratings, self.owner_id, status)
        watched = saved.watched_at is not None
        if watched:
            mine = next(
                (r.score for r in self.ratings if r.user_id == self.owner_id), None
            )
            rate = discord.ui.Select(
                placeholder=f"Your rating: {mine}/10" if mine else "Rate it out of 10",
                options=[
                    discord.SelectOption(
                        label=f"{n}/10", value=str(n), default=n == mine
                    )
                    for n in range(10, 0, -1)
                ],
            )
            rate.callback = self._rate
            items.append(layout.row(rate))  # changes what the card shows
        color = status.color if status else (Color.SUCCESS if watched else Color.INFO)
        self.add_item(layout.card(*items, color=color))

        if watched:
            buttons = [
                layout.button("Not watched", self._unwatch, emoji="↩️"),
                layout.button("Change date", self._ask_date, emoji="📅"),
            ]
        else:
            buttons = [
                layout.button(
                    "Watched", self._watch, emoji="✅",
                    style=discord.ButtonStyle.success,
                )
            ]  # fmt: skip
        buttons.append(
            layout.button(
                "Press again to remove" if self.removing else "Remove",
                self._remove,
                emoji="🗑️",
                style=discord.ButtonStyle.danger,
            )
        )
        if self.rolled and not watched:
            buttons.append(
                layout.button(
                    "Reroll",
                    self._roll if len(self.rows(TO_WATCH)) > 1 else None,
                    emoji="🎲",
                )
            )
        buttons.append(layout.button("Back to list", self._back, emoji="🔙"))
        buttons.append(discord.ui.Button(label="IMDb", url=saved.imdb_link))
        self.add_item(layout.row(*buttons))

    # ---------------- moving around ----------------

    def _tab(self, tab: str):
        async def go(interaction: discord.Interaction) -> None:
            self.tab, self.page, self.status = tab, 0, None
            await self.reload()  # others may have watched or added some
            await self.show(interaction)

        return go

    async def _turn(self, interaction: discord.Interaction, page: int) -> None:
        self.page, self.status = page, None
        await self.show(interaction)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.open_movie, self.rolled, self.removing, self.status = (
            None, False, False, None,
        )  # fmt: skip
        await self.reload()
        await self.show(interaction)

    async def _picked(self, interaction: discord.Interaction) -> None:
        self.rolled = False
        await self._show_movie(interaction, interaction.data["values"][0])

    async def _roll(self, interaction: discord.Interaction) -> None:
        await self.reload()
        choices = self.rows(TO_WATCH)
        if self.open_movie is not None and len(choices) > 1:
            choices = [m for m in choices if m.imdb_id != self.open_movie.imdb_id]
        if not choices:
            await refuse(
                interaction, "Nothing left to watch. Add one with `/movie add`."
            )
            return
        self.rolled = True
        await self._show_movie(interaction, random.choice(choices).imdb_id)

    # ---------------- reading ----------------

    async def reload(self) -> None:
        """Read the list again, and the open movie with its ratings: someone
        else may have changed them."""
        self.movies = await self.repo.for_guild(self.guild_id)
        if self.open_movie is not None:
            imdb_id = self.open_movie.imdb_id
            self.open_movie = next(
                (m for m in self.movies if m.imdb_id == imdb_id), None
            )
            self.ratings = (
                await self.repo.ratings(self.guild_id, imdb_id)
                if self.open_movie
                else []
            )

    async def load(self, imdb_id: str) -> bool:
        """Open this movie's card on the next draw. A movie saved before
        details were kept gets them from OMDb once (a few seconds: defer
        first). False if it's not on the list."""
        saved = await self.repo.get(self.guild_id, imdb_id)
        if saved is None:
            return False
        if saved.details is None:
            try:
                await self.repo.save_details(self.guild_id, await self.details(imdb_id))
            except MoviesError:
                pass  # the card shows what's saved; it tries again next time
        self.open_movie, self.removing, self.status = saved, False, None
        await self.reload()
        return self.open_movie is not None

    async def _show_movie(self, interaction: discord.Interaction, imdb_id: str) -> None:
        await interaction.response.defer()
        if not await self.load(imdb_id):
            self.open_movie, self.rolled = None, False
            self.status = Notice.info("ℹ️ That movie was removed.")
            await self.reload()
        await self.show(interaction)

    # ---------------- changing ----------------

    def _may_undo(self, interaction: discord.Interaction, saved: SavedMovie) -> bool:
        return saved.watched_by_id == interaction.user.id or is_owner_or_mod_check(
            interaction
        )

    async def _current(self, interaction: discord.Interaction) -> SavedMovie | None:
        """The open movie read again; None (and the list shown) if it's gone."""
        await self.reload()
        if self.open_movie is None:
            self.rolled, self.removing = False, False
            self.status = Notice.info("ℹ️ That movie was removed.")
            await self.show(interaction)
        return self.open_movie

    async def _watch(self, interaction: discord.Interaction) -> None:
        if (saved := await self._current(interaction)) is None:
            return
        if saved.watched_at is None:
            await self.repo.set_watched(
                self.guild_id, saved.imdb_id, utcnow(),
                interaction.user.id, interaction.user.display_name,
            )  # fmt: skip
        self.removing = False
        await self.reload()
        self.status = Notice.success("Marked watched today. Rate it below.")
        await self.show(interaction)

    async def _unwatch(self, interaction: discord.Interaction) -> None:
        if (saved := await self._current(interaction)) is None:
            return
        if not self._may_undo(interaction, saved):
            await refuse(
                interaction,
                f"Only {saved.watched_by_name} (who marked it) or a mod can mark "
                f"**{saved.title}** not watched.",
            )
            return
        await self.repo.set_watched(self.guild_id, saved.imdb_id, None)
        self.removing = False
        await self.reload()
        self.status = Notice.info("ℹ️ Back on the To watch list. Ratings are kept.")
        await self.show(interaction)

    async def _ask_date(self, interaction: discord.Interaction) -> None:
        saved = self.open_movie
        if saved is None:
            return
        if not self._may_undo(interaction, saved):
            await refuse(
                interaction,
                f"Only {saved.watched_by_name} (who marked it) or a mod can change "
                f"when **{saved.title}** was watched.",
            )
            return
        await interaction.response.send_modal(WatchedDateModal(self, saved))

    async def change_date(self, interaction: discord.Interaction, typed: str) -> None:
        """The Change date form was sent."""
        try:
            day = watched_day(typed, utcnow())
        except ValueError as e:
            await refuse(interaction, f"{e} Press **Change date** to try again.")
            return
        if (saved := await self._current(interaction)) is None:
            return
        if not await self.repo.set_watched_date(self.guild_id, saved.imdb_id, day):
            await refuse(interaction, f"**{saved.title}** isn't marked watched now.")
            return
        await self.reload()
        self.status = Notice.success(f"Watched {embeds.date(day)}.")
        await self.show(interaction)

    async def _rate(self, interaction: discord.Interaction) -> None:
        score = int(interaction.data["values"][0])
        if (saved := await self._current(interaction)) is None:
            return
        await self.repo.rate(
            self.guild_id, saved.imdb_id, interaction.user.id,
            interaction.user.display_name, score,
        )  # fmt: skip
        self.removing = False
        await self.reload()
        self.status = Notice.success(f"You rated it **{score}/10**.")
        await self.show(interaction)

    async def _remove(self, interaction: discord.Interaction) -> None:
        if (saved := await self._current(interaction)) is None:
            return
        if saved.added_by_id != interaction.user.id and not is_owner_or_mod_check(
            interaction
        ):
            await refuse(
                interaction,
                f"Only {saved.added_by_name} (who added it) or a mod can remove "
                f"**{saved.title}**.",
            )
            return
        if not self.removing:
            self.removing = True
            lost = (
                f" and its {embeds.plural(saved.ratings, 'rating')}"
                if saved.ratings
                else ""
            )
            self.status = Notice.info(
                f"⚠️ This takes **{saved.title}**{lost} off the list for good. "
                "Press **Press again to remove** to go ahead."
            )
            await self.show(interaction)
            return
        await self.repo.remove(self.guild_id, saved.imdb_id)
        self.open_movie, self.rolled, self.removing = None, False, False
        await self.reload()
        self.status = Notice.success(f"Removed **{saved.title}**.")
        await self.show(interaction)
