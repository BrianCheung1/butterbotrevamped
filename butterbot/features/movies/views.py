"""The Add a movie picker (V2), the server's movie board (`/movies`),
each movie's private card (rate it, mark it watched, remove it), the Full
list with To watch and Watched tabs, and Pick for tonight (decision 0012)."""

import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, time
from functools import partial

import discord

from butterbot.core import embeds, layout
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.clock import parse_stored_time, utcnow
from butterbot.core.embeds import Color, clip
from butterbot.core.layout import LastingLayout, OwnedLayout
from butterbot.core.notice import Notice
from butterbot.core.pagination import STEPS, page_buttons, page_count
from butterbot.core.replies import refuse
from butterbot.features.economy.views import FORM_TIMEOUT
from butterbot.features.movies.api import (
    Movie,
    MovieNotFound,
    MoviesError,
    MoviesNotConfigured,
    SearchResult,
)
from butterbot.features.movies.repository import (
    COMMENT_LIMIT,
    MovieRepository,
    Rating,
    SavedMovie,
)

PICKER_TIMEOUT = 180
PER_PAGE = 5  # movies a page in each section of the board
SHOWN_RATINGS = 15  # names on a card; the rest are counted
NO_SCORE = 0  # the rating form's "None": remove my rating
RATINGS_TEXT = 2600  # characters of ratings and comments a card shows at most
PRIVATE_TIMEOUT = 600  # a private message can only be edited for 15 minutes
WATCHING_ICON = "▶️"
# longer titles and names are cut on board and list lines, so 20 movies fit
# Discord's text limit whatever was typed
TITLE_SHOWN, NAME_SHOWN = 50, 20
TO_WATCH, WATCHING, WATCHED = "to_watch", "watching", "watched"
# the board's sections, in order: (heading, icon, menu placeholder)
SECTIONS = {
    WATCHING: ("Now watching", WATCHING_ICON, "Open a movie that's on now"),
    TO_WATCH: ("To watch", "🍿", "Open a movie to watch"),
    WATCHED: ("Watched", "✅", "Open a watched movie"),
}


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
    """Add a movie: the results with a menu, then the picked movie's card with
    Save, Back and IMDb under it, all on one private message. Search again
    asks for another title and shows its results here. Only the person who
    searched can use it."""

    private_kind = "movies"  # replaces the person's last movie card or search

    def __init__(
        self,
        owner_id: int,
        find: Callable[[str], Awaitable[list[SearchResult]]],
        details: Callable[[str], Awaitable[Movie]],
        save: Callable[[discord.Interaction, Movie, str | None], Awaitable[bool]],
        open_list: Callable[[discord.Interaction], Awaitable[None]],
    ) -> None:
        super().__init__(
            owner_id,
            hint="Press **Add a movie** on the movie board to search for your own.",
            timeout=PICKER_TIMEOUT,
        )
        self.find, self.details, self.save = find, details, save
        self.open_list = open_list
        self.query, self.results = "", []
        self.movie: Movie | None = None
        self.saved = False
        self.status: Notice | None = None

    async def search(self, query: str) -> None:
        """Look `query` up; what was found (or why nothing was) shows on the
        next draw."""
        self.query, self.movie, self.saved, self.status = query, None, False, None
        try:
            self.results = await self.find(query)
        except MoviesError as e:
            self.results = []
            if not isinstance(e, MovieNotFound):
                self.status = Notice.failure(error_text(e, query))
        if not self.results and self.status is None:
            self.status = Notice.failure(
                f"No movies found for **{clip(query, 100)}**. Check the spelling, "
                "or paste the movie's IMDb link."
            )

    def draw(self) -> None:
        again = layout.button("Search again", self._ask, emoji="🔍")
        listed = layout.button("Home", self._list, emoji="🏠")
        if self.movie is None:
            items = results_items(self.query, self.results) if self.results else [
                layout.heading(f"🎬 Searching for “{clip(self.query, 80)}”")
            ]  # fmt: skip
            if self.results:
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
                items.append(layout.row(select))  # picks what the card shows
            if self.status:
                items.append(layout.text(self.status.text))
            color = self.status.color if self.status else Color.INFO
            self.add_item(layout.card(*items, color=color))
            self.add_item(layout.row(again, listed))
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
        self.add_item(layout.row(save, back, again, listed, link))

    async def _ask(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(AddMovieModal(self._searched))

    async def _list(self, interaction: discord.Interaction) -> None:
        """Home: the server's list (a copy of the board) takes this
        message's place."""
        self.stop()
        await self.open_list(interaction)

    async def _searched(self, interaction: discord.Interaction, query: str) -> None:
        """The Search again form was sent: its results replace these."""
        await interaction.response.defer()  # OMDb can take a few seconds
        await self.search(query)
        await self.show(interaction)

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
        """Save to server list: a form for an optional note first."""
        if self.movie is None:
            return
        movie = self.movie
        await interaction.response.send_modal(
            NoteModal(f"Save {movie.title}", partial(self._saved, movie))
        )

    async def _saved(
        self, movie: Movie, interaction: discord.Interaction, note: str | None
    ) -> None:
        """The Save form was sent: save the movie it was opened for, even if
        another one is shown now."""
        if movie is not self.movie:
            added = await self.save(interaction, movie, note)
            self.status = Notice.success(f"Saved **{movie.title}**") if added else None
            await self.show(interaction)
            return
        if self.saved:
            await interaction.response.defer()
            return
        added = await self.save(interaction, movie, note)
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


def _linked(saved: SavedMovie) -> str:
    """The title as an IMDb link, cut to TITLE_SHOWN so a full board stays
    under Discord's text limit whatever was added."""
    shown = discord.utils.escape_markdown(clip(saved.title, TITLE_SHOWN))
    shown = shown.replace("[", "\\[").replace("]", "\\]")  # would end the link
    return f"**[{shown}]({saved.imdb_link})**"


def _year(saved: SavedMovie) -> str:
    return f" ({saved.details.year})" if saved.details and saved.details.year else ""


def list_line(n: int, saved: SavedMovie) -> str:
    """A movie to watch: number, title and year, its score, then who added it."""
    score = score_text(saved)
    title = f"`{n}.` {_linked(saved)}{_year(saved)}"
    title += f" • {score}" if score else ""
    by = _name(saved.added_by_name, NAME_SHOWN)
    return f"{title}\n-# added by {by}{_added(saved)}"


def watching_text(saved: SavedMovie) -> str:
    """'▶️ Now watching • started 20 minutes ago by Sam'."""
    return (
        f"{WATCHING_ICON} Now watching • started "
        f"{embeds.relative(saved.watching_at)} by {_name(saved.watching_by_name)}"
    )


def _name(name: str | None, cut: int | None = None) -> str:
    """A display name as typed, cut to `cut` characters on board and list
    lines: no formatting, mentions or links."""
    shown = name or "someone"
    shown = clip(shown, cut) if cut else shown
    return discord.utils.escape_mentions(discord.utils.escape_markdown(shown))


def quoted(comment: str) -> str:
    """A player's comment or note as a quote, shown as they typed it (no
    formatting, mentions or links)."""
    safe = discord.utils.escape_markdown(discord.utils.escape_mentions(comment))
    return f"-# 💬 “{safe}”"


def comment_text(typed: str) -> str | None:
    """What was typed in a comment or note box, or None when it was left
    empty (which clears it)."""
    return " ".join(typed.split()) or None


def ratings_block(ratings: list[Rating], viewer_id: int) -> str:
    """Everyone's score and comment, highest first, yours marked. Shows up to
    SHOWN_RATINGS, fewer when long comments would overfill the card."""
    if not ratings:
        return "No ratings yet. Rate it below."
    average = sum(r.score for r in ratings) / len(ratings)
    lines = [
        f"**Ratings** • ⭐ {average:.1f} from {embeds.plural(len(ratings), 'rating')}"
    ]
    size, shown = len(lines[0]), 0
    for r in ratings[:SHOWN_RATINGS]:
        you = " (you)" if r.user_id == viewer_id else ""
        line = f"{embeds.pill(f'{r.score}/10')} {r.user_name}{you}"
        if r.comment:
            line += "\n" + quoted(r.comment)
        if size + len(line) > RATINGS_TEXT:
            break
        lines.append(line)
        size, shown = size + len(line) + 1, shown + 1
    if len(ratings) > shown:
        lines.append(f"-# and {len(ratings) - shown} more")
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
    if saved.added_note:
        facts.append(quoted(saved.added_note))
    if saved.watching:
        facts.append(watching_text(saved))
    elif saved.watched_at is None:
        facts.append("🍿 Not watched yet")
    else:
        facts.append(
            f"✅ Watched {embeds.date(saved.watched_at)}"
            f" • marked by {saved.watched_by_name}"
        )
    items += [layout.divider(), layout.text("\n".join(facts))]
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


class NoteModal(discord.ui.Modal):
    """The adder's optional note on why to watch it: asked by Save to server
    list, changed with Edit note on the movie's card."""

    def __init__(
        self,
        title: str,
        sent: Callable[[discord.Interaction, str | None], Awaitable[None]],
        current: str | None = None,
    ) -> None:
        super().__init__(title=clip(title, 45), timeout=FORM_TIMEOUT)
        self.sent = sent
        self.note = discord.ui.TextInput(
            placeholder="Best heist movie ever",
            required=False,
            max_length=COMMENT_LIMIT,
            default=current,
        )
        empty = "Empty it to remove yours" if current else "Leave empty to skip"
        self.add_item(
            discord.ui.Label(
                text="Note (optional)",
                description=f"Why watch it? Up to {COMMENT_LIMIT} characters, "
                f"shown on its card. {empty}",
                component=self.note,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.sent(interaction, comment_text(self.note.value))


class ReviewModal(discord.ui.Modal):
    """Rate & comment (Edit rating once rated): a score out of 10 and an
    optional comment."""

    def __init__(self, hub: "MovieHub", saved: SavedMovie, mine: Rating | None):
        super().__init__(title=clip(f"Rate {saved.title}", 45), timeout=FORM_TIMEOUT)
        self.hub = hub
        self.score = discord.ui.Select(
            placeholder="Out of 10",
            options=[
                discord.SelectOption(
                    label=f"{n}/10",
                    value=str(n),
                    default=mine is not None and n == mine.score,
                )
                for n in range(10, 0, -1)
            ],
        )
        if mine is not None:
            self.score.append_option(
                discord.SelectOption(
                    label="None: remove my rating",
                    value=str(NO_SCORE),
                    description="Takes your score and comment off",
                    emoji="❌",
                )
            )
        self.comment = discord.ui.TextInput(
            placeholder="Great ending, slow start",
            required=False,
            max_length=COMMENT_LIMIT,
            default=mine.comment if mine and mine.comment else None,
        )
        changing = "Your rating now. None removes it" if mine else "Pick a score"
        self.add_item(
            discord.ui.Label(
                text="Your rating",
                description=f"{changing}: 10 is the best",
                component=self.score,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Comment (optional)",
                description=f"Up to {COMMENT_LIMIT} characters, shown under your "
                "rating. Empty it to remove yours",
                component=self.comment,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.hub.review(
            interaction, int(self.score.values[0]), comment_text(self.comment.value)
        )


def may_note(user_id: int, saved: SavedMovie) -> bool:
    """Edit note: only whoever added it (the note is in their words)."""
    return saved.added_by_id == user_id


def may_mark(user_id: int, is_mod: bool, saved: SavedMovie) -> bool:
    """Watched, Not watched and Change date: whoever added it, or a mod."""
    return is_mod or saved.added_by_id == user_id


def may_remove(user_id: int, is_mod: bool, saved: SavedMovie) -> bool:
    """Remove: a mod, or whoever added it while it's still to watch (a watched
    movie's ratings stay unless a mod removes it)."""
    return is_mod or (saved.added_by_id == user_id and saved.watched_at is None)


Changed = Callable[[], Awaitable[None]]


async def nothing_changed() -> None:
    pass


class MovieHub(OwnedLayout):
    """Someone's own copy of the movie board (opened by Next under a
    section), whose sections' pages turn here, and a movie's own card,
    private to whoever opened it. On a movie's card anyone can rate it 1-10; whoever added it or a
    mod can mark it watched (or not) and change the date; Remove is theirs
    while it's to watch, a mod's after."""

    private_kind = "movies"  # replaces the person's last movie card or search

    def __init__(
        self,
        repo: MovieRepository,
        details: Callable[[str], Awaitable[Movie]],
        movies: list[SavedMovie],
        interaction: discord.Interaction,
        actions: "BoardActions",
        on_change: Changed = nothing_changed,
        on_turn: Callable[[dict[str, int]], None] = lambda pages: None,
    ) -> None:
        super().__init__(
            interaction.user.id,
            hint="Open a movie from the movie board to get your own.",
            timeout=PRIVATE_TIMEOUT,
            origin=interaction,
        )
        self.repo, self.details, self.on_change = repo, details, on_change
        self.actions = actions  # Pick for tonight and Add a movie, as on the board
        self.on_turn = on_turn  # told each section's page after a turn
        self.guild_id = interaction.guild_id
        self.guild_name = interaction.guild.name
        self.is_mod = is_owner_or_mod_check(interaction)
        self.movies = movies
        self.pages = dict.fromkeys(SECTIONS, 0)  # each section's page
        self.open_movie: SavedMovie | None = None
        self.ratings: list[Rating] = []
        self.removing = False  # Remove pressed once: asks to press again
        self.status: Notice | None = None

    # ---------------- what's shown ----------------

    def draw(self) -> None:
        if self.open_movie is not None:
            self._draw_card(self.open_movie)
        else:
            self._draw_list()

    def _draw_list(self) -> None:
        self.pages = fit_pages(self.movies, self.pages)
        items = board_items(
            self.guild_name,
            self.movies,
            self.pages,
            menu=lambda tab, shown: movie_menu(
                shown, self._picked, placeholder=SECTIONS[tab][2]
            ),
            pager=self._pager,
        )
        if self.status:
            items.insert(1, layout.text(self.status.text))
        self.add_item(layout.card(*items))
        self.add_item(
            layout.row(
                layout.button("Pick for tonight", self.actions.tonight, emoji="🎲",
                              style=discord.ButtonStyle.success),
                layout.button("Add a movie", self.actions.add, emoji="➕",
                              style=discord.ButtonStyle.primary),
            )
        )  # fmt: skip

    def _pager(self, tab: str, count: int) -> list[discord.ui.Item]:
        pages = page_count(count, PER_PAGE)
        if pages <= 1:
            return []
        return [layout.row(*page_buttons(self.pages[tab], pages, self._turn(tab)))]

    def _draw_card(self, saved: SavedMovie) -> None:
        status = self.status
        items = saved_items(saved, self.ratings, self.owner_id, status)
        rated = any(r.user_id == self.owner_id for r in self.ratings)
        # these change what the card shows: inside it
        card_buttons = [
            layout.button(
                "Edit rating" if rated else "Rate & comment",
                self._ask_review,
                emoji="⭐",
                style=discord.ButtonStyle.primary,
            )
        ]
        if may_note(self.owner_id, saved):
            card_buttons.append(
                layout.button(
                    "Edit note" if saved.added_note else "Add note",
                    self._ask_note,
                    emoji="💬",
                )
            )
        items.append(layout.row(*card_buttons))
        watched_ = saved.watched_at is not None
        color = status.color if status else (Color.SUCCESS if watched_ else Color.INFO)
        self.add_item(layout.card(*items, color=color))

        buttons = []
        if not watched_:  # anyone says what's on now
            buttons.append(
                layout.button("Stop watching", self._stop_watching, emoji="⏹️")
                if saved.watching
                else layout.button(
                    "Now watching",
                    self._start_watching,
                    emoji=WATCHING_ICON,
                    style=discord.ButtonStyle.primary,
                )
            )
        if may_mark(self.owner_id, self.is_mod, saved):
            if watched_:
                buttons += [
                    layout.button("Not watched", self._unwatch, emoji="↩️"),
                    layout.button("Change date", self._ask_date, emoji="📅"),
                ]
            else:
                buttons.append(
                    layout.button(
                        "Watched",
                        self._watch,
                        emoji="✅",
                        style=discord.ButtonStyle.success,
                    )
                )
        if may_remove(self.owner_id, self.is_mod, saved):
            buttons.append(
                layout.button(
                    "Press again to remove" if self.removing else "Remove",
                    self._remove,
                    emoji="🗑️",
                    style=discord.ButtonStyle.danger,
                )
            )
        buttons.append(layout.button("Home", self._back, emoji="🏠"))
        buttons.append(discord.ui.Button(label="IMDb", url=saved.imdb_link))
        self.add_item(layout.row(*buttons))

    # ---------------- moving around ----------------

    def _turn(self, tab: str):
        async def go(interaction: discord.Interaction, page: int) -> None:
            self.pages[tab], self.status = page, None
            self.on_turn(self.pages)
            await self.reload()  # others may have watched or added some
            await self.show(interaction)

        return go

    async def _back(self, interaction: discord.Interaction) -> None:
        self.open_movie, self.removing, self.status = None, False, None
        await self.reload()
        await self.show(interaction)

    async def _picked(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()  # an old movie's details can be slow
        if not await self.load(interaction.data["values"][0]):
            self.status = Notice.info("ℹ️ That movie was removed.")
            await self.reload()
        await self.show(interaction)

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

    # ---------------- changing ----------------

    async def _current(self, interaction: discord.Interaction) -> SavedMovie | None:
        """The open movie read again; None (and the list shown) if it's gone."""
        await self.reload()
        if self.open_movie is None:
            self.removing = False
            self.status = Notice.info("ℹ️ That movie was removed.")
            await self.show(interaction)
        return self.open_movie

    async def _done(self, interaction: discord.Interaction, status: Notice) -> None:
        """Show what a change did, then redraw the board for everyone."""
        self.removing = False
        await self.reload()
        self.status = status
        await self.show(interaction)
        await self.on_change()

    async def _refuse_mark(self, interaction, saved: SavedMovie) -> bool:
        if may_mark(interaction.user.id, is_owner_or_mod_check(interaction), saved):
            return False
        await refuse(
            interaction,
            f"Only {saved.added_by_name} (who added it) or a mod can change "
            f"whether **{saved.title}** was watched.",
        )
        return True

    async def _watch(self, interaction: discord.Interaction) -> None:
        if (saved := await self._current(interaction)) is None:
            return
        if await self._refuse_mark(interaction, saved):
            return
        if saved.watched_at is None:
            await self.repo.set_watched(
                self.guild_id, saved.imdb_id, utcnow(),
                interaction.user.id, interaction.user.display_name,
            )  # fmt: skip
        await self._done(interaction, Notice.success("Marked watched today."))

    async def _start_watching(self, interaction: discord.Interaction) -> None:
        if (saved := await self._current(interaction)) is None:
            return
        if saved.watching:  # pressed on a card drawn before someone else did
            await refuse(
                interaction,
                f"**{saved.title}** is already on: "
                f"{watching_text(saved).removeprefix(WATCHING_ICON + ' ')}.",
            )
            return
        if not await self.repo.set_watching(
            self.guild_id, saved.imdb_id, utcnow(), interaction.user.display_name
        ):
            await refuse(
                interaction, f"**{saved.title}** is already on, or already watched."
            )
            return
        await self._done(
            interaction,
            Notice.success(
                f"{WATCHING_ICON} Now watching: it's at the top of the movie board."
            ),
        )

    async def _stop_watching(self, interaction: discord.Interaction) -> None:
        if (saved := await self._current(interaction)) is None:
            return
        if not saved.watching or not await self.repo.set_watching(
            self.guild_id, saved.imdb_id, None
        ):
            await refuse(interaction, f"**{saved.title}** isn't on right now.")
            return
        await self._done(
            interaction,
            Notice.info(
                "ℹ️ Not on any more: back on To watch. Once it's finished, whoever "
                "added it or a mod marks it **Watched**."
            ),
        )

    async def _unwatch(self, interaction: discord.Interaction) -> None:
        if (saved := await self._current(interaction)) is None:
            return
        if await self._refuse_mark(interaction, saved):
            return
        await self.repo.set_watched(self.guild_id, saved.imdb_id, None)
        await self._done(
            interaction, Notice.info("ℹ️ Back on the To watch list. Ratings are kept.")
        )

    async def _ask_date(self, interaction: discord.Interaction) -> None:
        saved = self.open_movie
        if saved is None or await self._refuse_mark(interaction, saved):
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
        await self._done(interaction, Notice.success(f"Watched {embeds.date(day)}."))

    async def _ask_note(self, interaction: discord.Interaction) -> None:
        saved = self.open_movie
        if saved is None:
            return
        title = f"{'Edit' if saved.added_note else 'Add'} note: {saved.title}"
        await interaction.response.send_modal(
            NoteModal(title, self.change_note, saved.added_note)
        )

    async def change_note(
        self, interaction: discord.Interaction, note: str | None
    ) -> None:
        """The Edit note form was sent."""
        if (saved := await self._current(interaction)) is None:
            return
        if not may_note(interaction.user.id, saved):
            await refuse(interaction, f"Only {saved.added_by_name} can edit this note.")
            return
        await self.repo.set_note(self.guild_id, saved.imdb_id, note)
        await self._done(
            interaction, Notice.success("Note saved." if note else "Note removed.")
        )

    async def _ask_review(self, interaction: discord.Interaction) -> None:
        saved = self.open_movie
        if saved is None:
            return
        mine = next((r for r in self.ratings if r.user_id == interaction.user.id), None)
        await interaction.response.send_modal(ReviewModal(self, saved, mine))

    async def review(
        self, interaction: discord.Interaction, score: int, comment: str | None
    ) -> None:
        """The Rate & comment form was sent (NO_SCORE: remove theirs)."""
        if (saved := await self._current(interaction)) is None:
            return
        if score == NO_SCORE:
            removed = await self.repo.unrate(
                self.guild_id, saved.imdb_id, interaction.user.id
            )
            text = "Your rating was removed." if removed else "You hadn't rated it."
            await self._done(interaction, Notice.success(text))
            return
        await self.repo.review(
            self.guild_id, saved.imdb_id, interaction.user.id,
            interaction.user.display_name, score, comment,
        )  # fmt: skip
        said = " with your comment" if comment else ""
        await self._done(
            interaction, Notice.success(f"You rated it **{score}/10**{said}.")
        )

    async def _remove(self, interaction: discord.Interaction) -> None:
        if (saved := await self._current(interaction)) is None:
            return
        if not may_remove(
            interaction.user.id, is_owner_or_mod_check(interaction), saved
        ):
            who = "a mod" if saved.watched_at else f"{saved.added_by_name} or a mod"
            await refuse(interaction, f"Only {who} can remove **{saved.title}**.")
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
        self.open_movie = None
        await self._done(interaction, Notice.success(f"Removed **{saved.title}**."))


# ---------------- the movie board ----------------


def to_watch(movies: list[SavedMovie]) -> list[SavedMovie]:
    """Not watched yet, and not on right now."""
    return [m for m in movies if m.watched_at is None and not m.watching]


def now_watching(movies: list[SavedMovie]) -> list[SavedMovie]:
    """Being watched now, the one started first first."""
    return sorted((m for m in movies if m.watching), key=lambda m: m.watching_at)


def watched(movies: list[SavedMovie]) -> list[SavedMovie]:
    """Watched movies, the latest first."""
    return sorted(
        (m for m in movies if m.watched_at is not None),
        key=lambda m: m.watched_at,
        reverse=True,
    )


def movie_menu(
    movies: list[SavedMovie],
    callback,
    custom_id: str | None = None,
    placeholder: str = "Open a movie: its card, rating and more",
) -> discord.ui.Select:
    """A menu of these movies (at most 25) that opens the one picked."""
    menu = discord.ui.Select(
        placeholder=placeholder,
        options=[
            discord.SelectOption(label=clip(m.title, 100), value=m.imdb_id)
            for m in movies[:25]
        ]
        or [discord.SelectOption(label="No movies yet", value="none")],
        disabled=not movies,
        **({"custom_id": custom_id} if custom_id else {}),
    )
    menu.callback = callback
    return menu


def fit_pages(
    movies: list[SavedMovie], pages: dict[str, int] | None = None
) -> dict[str, int]:
    """Each section's page, kept within its pages (the list may have
    shrunk); page 1 for any not given."""
    pages = pages or {}
    return {
        tab: max(0, min(pages.get(tab, 0), page_count(len(rows), PER_PAGE) - 1))
        for tab, rows in _sections(movies).items()
    }


def _sections(movies: list[SavedMovie]) -> dict[str, list[SavedMovie]]:
    return {
        WATCHING: now_watching(movies),
        TO_WATCH: to_watch(movies),
        WATCHED: watched(movies),
    }


def board_items(
    guild_name: str,
    movies: list[SavedMovie],
    pages: dict[str, int],
    menu: Callable[[str, list[SavedMovie]], discord.ui.Select],
    pager: Callable[[str, int], list[discord.ui.Item]],
    every_section: bool = False,
) -> list[discord.ui.Item]:
    """The movie board's card, public or someone's own copy: Now watching
    (when something is on), To watch and Watched (once something is), each
    showing page `pages[tab]` with its own menu and, from `pager`, its
    Previous and Next. every_section: all three, even empty."""
    items: list[discord.ui.Item] = [layout.heading(f"🎬 {guild_name}'s movies")]
    for tab, rows in _sections(movies).items():
        if not rows and tab != TO_WATCH and not every_section:
            continue
        name, icon, _ = SECTIONS[tab]
        start = pages[tab] * PER_PAGE
        shown = rows[start : start + PER_PAGE]
        if tab == TO_WATCH:
            lines = [list_line(n, m) for n, m in enumerate(shown, start + 1)]
        elif tab == WATCHING:
            lines = [now_line(m) for m in shown]
        else:
            lines = [watched_line(m) for m in shown]
        total = page_count(len(rows), PER_PAGE)
        if total > 1:
            lines.append(f"-# Page {pages[tab] + 1}/{total}")
        if len(items) > 1:
            items.append(layout.divider())
        items.append(
            layout.block(
                f"{icon} {name} ({len(rows)})",
                "\n".join(lines) or "Nothing yet. Press **Add a movie**.",
            )
        )
        if shown or every_section:
            items.append(layout.row(menu(tab, shown)))
        items += pager(tab, len(rows))
    items.append(
        layout.small(
            "Anyone can add and rate movies, and mark one Now watching • "
            "whoever added one, or a mod, marks it watched"
        )
    )
    return items


@dataclass(frozen=True)
class BoardActions:
    """What the board's controls do (the cog's methods), for any post."""

    open: Callable[[discord.Interaction, str], Awaitable[None]]
    tonight: Callable[[discord.Interaction], Awaitable[None]]
    add: Callable[[discord.Interaction], Awaitable[None]]
    full: Callable[[discord.Interaction], Awaitable[None]]
    # Previous or Next under a section (tab, step): the poster's board turns,
    # anyone else gets their own copy a page on
    turn: Callable[[discord.Interaction, str, int], Awaitable[None]]


class MovieBoard(LastingLayout):
    """The server's movie board (`/movies`): what's to watch and what was
    watched lately, for everyone, redrawn whenever anything changes. Every
    control answers only whoever used it, privately (Pick for tonight
    posts its pick). Lasting: it works after a restart. Without movies it's
    the copy cog_load registers so old posts' clicks arrive."""

    def __init__(
        self,
        actions: BoardActions,
        guild_name: str = "",
        movies: list[SavedMovie] | None = None,
        pages: dict[str, int] | None = None,
    ) -> None:
        super().__init__()
        self.actions, self.guild_name = actions, guild_name
        self.movies = movies or []
        self.pages = fit_pages(self.movies, pages)
        # cog_load's copy (no movies) holds every control, so each is heard
        self.listening = movies is None
        self.redraw()

    def draw(self) -> None:
        self.add_item(
            layout.card(
                *board_items(
                    self.guild_name,
                    self.movies,
                    self.pages,
                    menu=lambda tab, shown: movie_menu(
                        shown,
                        self._open,
                        custom_id=f"movie:open:{tab}",
                        placeholder=SECTIONS[tab][2],
                    ),
                    pager=self._pager,
                    every_section=self.listening,
                )
            )
        )
        if self.listening:  # boards posted before each section had its own menu
            self.add_item(
                layout.row(movie_menu([], self._open, custom_id="movie:open"))
            )
        buttons = [
            layout.button("Pick for tonight", self.actions.tonight, emoji="🎲",
                          style=discord.ButtonStyle.success,
                          custom_id="movie:tonight"),
            layout.button("Add a movie", self.actions.add, emoji="➕",
                          style=discord.ButtonStyle.primary,
                          custom_id="movie:add"),
        ]  # fmt: skip
        if self.listening:  # boards posted before the board was the full list
            buttons.append(
                layout.button("Full list", self.actions.full, custom_id="movie:full")
            )
        self.add_item(layout.row(*buttons))

    def _pager(self, tab: str, count: int) -> list[discord.ui.Item]:
        """Previous and Next under a section with more than a page, with fixed
        ids so they work after a restart. cog_load's copy has both, pressable."""
        pages = page_count(count, PER_PAGE)
        if pages <= 1 and not self.listening:
            return []
        page = self.pages[tab]
        buttons = []
        for (label, icon, step), way, end in zip(
            STEPS, ("prev", "next"), (0, pages - 1), strict=True
        ):
            press = partial(self.actions.turn, tab=tab, step=step)
            at_end = page == end and not self.listening
            buttons.append(
                layout.button(
                    label,
                    None if at_end else press,
                    emoji=icon,
                    custom_id=f"movie:{way}:{tab}",
                )
            )
        return [layout.row(*buttons)]

    async def _open(self, interaction: discord.Interaction) -> None:
        await self.actions.open(interaction, interaction.data["values"][0])


def now_line(saved: SavedMovie) -> str:
    """A movie on now: title and year, then when it started and who started it."""
    return (
        f"{_linked(saved)}{_year(saved)}\n"
        f"-# started {embeds.relative(saved.watching_at)} by "
        f"{_name(saved.watching_by_name, NAME_SHOWN)}"
    )


def watched_line(saved: SavedMovie) -> str:
    """A watched movie on one line: title, the date, its score."""
    score = score_text(saved)
    return (
        f"{_linked(saved)} • "
        f"{embeds.date(saved.watched_at)}{f' • {score}' if score else ''}"
    )


class TonightPick(OwnedLayout):
    """Pick for tonight: a random movie nobody has watched, posted for the
    channel, with Reroll for whoever asked."""

    def __init__(self, user_id: int, movies: list[SavedMovie]) -> None:
        super().__init__(
            user_id,
            hint="Press **Pick for tonight** on the movie board for your own pick.",
            timeout=PICKER_TIMEOUT,
        )
        self.movies = movies
        self.pick = random.choice(movies)

    def draw(self) -> None:
        saved = self.pick
        details = saved.details
        facts = " • ".join(
            x for x in (details.year, details.runtime, details.genre) if x
        ) if details else ""  # fmt: skip
        head = f"## 🎲 Tonight: {saved.title}" + (f"\n-# {facts}" if facts else "")
        items = [layout.top(head, details and details.poster, f"{saved.title} poster")]
        if details and details.plot:
            items.append(layout.text(clip(details.plot, 500)))
        score = score_text(saved)
        items.append(
            layout.small(
                f"Added by {saved.added_by_name}{f' • {score}' if score else ''}"
            )
        )
        self.add_item(layout.card(*items))
        self.add_item(
            layout.row(
                layout.button(
                    "Reroll", self._reroll if len(self.movies) > 1 else None, emoji="🎲"
                ),
                discord.ui.Button(label="IMDb", url=saved.imdb_link),
            )
        )

    async def _reroll(self, interaction: discord.Interaction) -> None:
        self.pick = random.choice([m for m in self.movies if m is not self.pick])
        await self.show(interaction)


class AddMovieModal(discord.ui.Modal):
    """The board's Add a movie: the title to search for."""

    def __init__(self, search: Callable[[discord.Interaction, str], Awaitable[None]]):
        super().__init__(title="Add a movie", timeout=FORM_TIMEOUT)
        self.search = search
        self.title_input = discord.ui.TextInput(
            placeholder="Interstellar", min_length=1, max_length=200
        )
        self.add_item(
            discord.ui.Label(
                text="Movie title or IMDb link",
                description="You pick the right one next. Not found? Paste its "
                "IMDb link",
                component=self.title_input,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.search(interaction, self.title_input.value.strip())
