"""/movie add (search, pick, save, back), /movie list and its autocomplete,
run end to end with a fake movie database."""

from datetime import UTC, datetime
from types import SimpleNamespace

import discord
import pytest

from butterbot.features.movies.api import Movie, MovieNotFound, OmdbUnavailable
from butterbot.features.movies.api import SearchResult as Result
from butterbot.features.movies.cog import Movies
from tests.fakes import (
    FakeBot,
    FakeInteraction,
    FakeUser,
    fill,
    layout_text,
    pick,
    press,
)

RESULTS = [Result("tt1", "Alien", "1979"), Result("tt2", "Aliens", "1986")]


def movie(imdb_id="tt1", title="Alien", poster="https://img/alien.jpg") -> Movie:
    return Movie(
        imdb_id, title, "1979", "117 min", "Horror", "Ridley Scott",
        "Sigourney Weaver", "In space, no one can hear you scream.", poster, "8.5",
    )  # fmt: skip


class FakeOmdb:
    """The movie database: `search` answers with `results`, or raises `error`."""

    configured = True

    def __init__(self, results=RESULTS, error=None) -> None:
        self.results = results
        self.error = error

    async def search(self, title):
        if self.error:
            raise self.error
        return self.results

    async def details(self, imdb_id):
        if self.error:
            raise self.error
        return movie(imdb_id, next(r.title for r in RESULTS if r.imdb_id == imdb_id))

    async def close(self):
        pass


@pytest.fixture
def cog(db):
    cog = Movies(FakeBot(db))
    cog.api = FakeOmdb()
    return cog


def in_server(user=None) -> FakeInteraction:
    i = FakeInteraction(user or FakeUser(7, "Ripley"))
    i.guild_id = 1
    i.guild = SimpleNamespace(id=1, name="Nostromo")
    return i


async def search(cog, title="alien"):
    await cog.add.callback(cog, i := in_server(), title)
    return i


# ---------------- /movie add ----------------


async def test_searching_shows_results_to_pick_from(cog):
    i = await search(cog)
    assert i.deferred
    [reply] = i.followups
    view = reply["view"]
    assert "**Alien** (1979)" in layout_text(view) and view.owner_id == 7
    [card] = [c for c in view.children if isinstance(c, discord.ui.Container)]
    assert any(isinstance(c, discord.ui.Select) for c in card.walk_children())


async def test_pick_save_and_back(cog):
    view = (await search(cog)).followups[0]["view"]
    await pick(view, "tt1", p := in_server())
    assert p.deferred  # OMDb can be slow: answered first
    card = layout_text(view)
    assert card.startswith("## 🎬 Alien")
    assert "⭐ IMDb **8.5/10** • 🎥 Ridley Scott" in card
    [thumb] = [c for c in view.walk_children() if isinstance(c, discord.ui.Thumbnail)]
    assert thumb.media.url == "https://img/alien.jpg"

    await press(view, "Save to server list", s := in_server())
    assert "Saved by" in layout_text(view) and s.edits
    assert [m.title for m in await cog.repo.for_guild(1)] == ["Alien"]
    saved = next(c for c in view.walk_children() if getattr(c, "label", "") == "Saved")
    assert saved.disabled

    await press(view, "Back to results", in_server())
    assert layout_text(view).startswith("## 🎬 Results for")
    await pick(view, "tt1", in_server())
    await press(view, "Save to server list", in_server())
    assert "Already on this server's list" in layout_text(view)
    assert len(await cog.repo.for_guild(1)) == 1


async def test_a_movie_that_fails_to_load_is_refused_privately(cog):
    view = (await search(cog)).followups[0]["view"]
    cog.api.error = OmdbUnavailable("down")
    await pick(view, "tt1", p := in_server())
    [refusal] = p.sent or p.followups
    text = refusal["embed"].description
    assert refusal["ephemeral"] and "Couldn't load that movie" in text
    assert "isn't responding" in text and "down" not in text  # no raw error


@pytest.mark.parametrize(
    "error, text",
    [
        (MovieNotFound("none"), "No movies found for **zzz**."),
        (OmdbUnavailable("down"), "isn't responding"),
    ],
)
async def test_search_errors_are_private(cog, error, text):
    cog.api.error = error
    i = await search(cog, "zzz")
    [refusal] = i.followups
    assert refusal["ephemeral"] and text in refusal["embed"].description


async def test_no_results_is_private(cog):
    cog.api.results = []
    [refusal] = (await search(cog, "zzz")).followups
    assert refusal["ephemeral"] and "No movies found" in refusal["embed"].description


def test_a_card_without_extras_still_reads_well():
    from butterbot.core.layout import Still
    from butterbot.features.movies.views import movie_items

    bare = Movie("tt9", "Unknown", None, None, None, None, None, None, None, None)
    assert layout_text(Still(*movie_items(bare))) == "## 🎬 Unknown\nNo plot available."


# ---------------- /movie list: the hub ----------------


class Perms:
    def __init__(self, mod: bool) -> None:
        self.moderate_members = mod


def member(user_id=7, name="Ripley", mod=False) -> FakeInteraction:
    """Someone in the server who can (or can't) time out members."""
    i = in_server(FakeUser(user_id, name))
    seat = SimpleNamespace(guild_permissions=Perms(mod))
    i.guild = SimpleNamespace(id=1, name="Nostromo", get_member=lambda _id: seat)
    i.client = SimpleNamespace(owner_id=None)
    return i


async def save(cog, n: int, **details) -> None:
    for k in range(n):
        film = Movie(
            f"tt{k}", f"Movie {k:02}", details.get("year", "2000"), None, None,
            None, None, details.get("plot"), None, None,
        )  # fmt: skip
        await cog.repo.add(1, film, 7, "Ripley")


async def hub(cog, title=None, who=None):
    await cog.list_movies.callback(cog, i := who or member(), title)
    [reply] = i.sent or i.followups
    return reply["view"]


async def test_an_empty_list_says_how_to_add_one(cog):
    text = layout_text(screen := await hub(cog))
    assert "`/movie add`" in text and "0 movies" in text
    tonight = next(c for c in screen.walk_children() if getattr(c, "label", "") ==
                   "Pick for tonight")  # fmt: skip
    assert tonight.disabled  # nothing to pick from


async def test_the_list_pages_ten_at_a_time(cog):
    await save(cog, 12)
    text = layout_text(screen := await hub(cog))
    assert "## 🎬 Nostromo's movies" in text and "**[Movie 00]" in text
    assert "(2000)" in text and "added by Ripley" in text
    assert "Page 1/2 • 12 movies" in text and "Movie 10" not in text
    await press(screen, "Next", n := member())
    assert "Movie 10" in layout_text(n.edits[0]["view"])


async def watch_first(cog, who=None):
    """Open Movie 00 from the menu and mark it watched."""
    screen = await hub(cog, who=who)
    await pick(screen, "tt0", member())
    await press(screen, "Watched", member(8, "Dallas"))
    return screen


async def test_watched_moves_a_movie_to_the_watched_tab(cog):
    await save(cog, 2)
    screen = await watch_first(cog)
    text = layout_text(screen)
    assert "✅ Watched <t:" in text and "marked by Dallas" in text
    assert "No ratings yet" in text
    await press(screen, "Back to list", member())
    text = layout_text(screen)
    assert "**[Movie 00]" not in text and "To watch (1)" not in text
    labels = [getattr(c, "label", "") for c in screen.walk_children()]
    assert "To watch (1)" in labels and "Watched (1)" in labels
    await press(screen, "Watched (1)", member())
    text = layout_text(screen)
    assert "**[Movie 00]" in text and "watched <t:" in text


async def test_rating_shows_everyones_scores_and_the_average(cog):
    await save(cog, 1)
    screen = await watch_first(cog)
    await pick(screen, "9", member())
    text = layout_text(screen)
    assert "You rated it **9/10**" in text and "Ripley (you)" in text
    await cog.repo.rate(1, "tt0", 8, "Dallas", 6)
    await pick(screen, "8", member())  # changes yours, reads theirs
    text = layout_text(screen)
    assert "⭐ 7.0 from 2 ratings" in text and "`6/10` Dallas" in text
    menu = next(c for c in screen.walk_children() if isinstance(c, discord.ui.Select))
    assert menu.placeholder == "Your rating: 8/10"
    await press(screen, "Back to list", member())
    await press(screen, "Watched (1)", member())
    assert "⭐ 7.0 (2 ratings)" in layout_text(screen)


async def test_only_whoever_marked_it_or_a_mod_can_undo_watched(cog):
    await save(cog, 1)
    screen = await watch_first(cog)  # marked by Dallas (8)
    await press(screen, "Not watched", r := member())
    [refusal] = r.sent
    assert refusal["ephemeral"] and "Only Dallas (who marked it)" in (
        refusal["embed"].description
    )
    await press(screen, "Not watched", member(9, "Ash", mod=True))
    assert "Back on the To watch list" in layout_text(screen)
    assert (await cog.repo.get(1, "tt0")).watched_at is None


async def test_change_date_form(cog):
    await save(cog, 1)
    screen = await watch_first(cog)
    await press(screen, "Change date", m := member(8, "Dallas"))
    [form] = m.modals
    fill(form, "day", "2026-13-01")
    await form.on_submit(bad := member(8))
    assert "like 2026-12-25" in bad.sent[0]["embed"].description
    fill(form, "day", "2026-12-01")
    await form.on_submit(member(8))
    saved = await cog.repo.get(1, "tt0")
    assert saved.watched_at == datetime(2026, 12, 1, 12, tzinfo=UTC)
    assert "Watched <t:" in layout_text(screen)


def test_a_watched_day_cant_be_in_the_future():
    from butterbot.features.movies.views import watched_day

    today = datetime(2026, 12, 28, 3, tzinfo=UTC)
    assert watched_day(" 2026-12-28 ", today).hour == 12
    with pytest.raises(ValueError, match="hasn't happened"):
        watched_day("2026-12-29", today)


async def test_remove_asks_twice_and_only_for_the_adder_or_a_mod(cog):
    await save(cog, 2)
    screen = await hub(cog)
    await pick(screen, "tt0", member())
    await press(screen, "Remove", r := member(8, "Dallas"))
    assert "Only Ripley (who added it) or a mod" in r.sent[0]["embed"].description
    await cog.repo.rate(1, "tt0", 8, "Dallas", 6)
    await press(screen, "Remove", member())
    assert "and its 1 rating off the list for good" in layout_text(screen)
    await press(screen, "Press again to remove", member())
    assert "Removed **Movie 00**" in layout_text(screen)
    assert [m.imdb_id for m in await cog.repo.for_guild(1)] == ["tt1"]


async def test_a_movie_removed_elsewhere_says_so(cog):
    await save(cog, 2)
    screen = await hub(cog)
    await pick(screen, "tt0", member())
    await cog.repo.remove(1, "tt0")
    await press(screen, "Watched", member())
    assert "That movie was removed" in layout_text(screen)


async def test_pick_for_tonight_and_reroll(cog):
    await save(cog, 3)
    await cog.repo.set_watched(1, "tt2", datetime(2026, 12, 1, tzinfo=UTC), 7, "R")
    screen = await hub(cog)
    await press(screen, "Pick for tonight", member())
    first = screen.open_movie.imdb_id
    assert first in ("tt0", "tt1")  # never a watched one
    await press(screen, "Reroll", member())
    assert screen.open_movie.imdb_id not in (first, "tt2")
    await press(screen, "Watched", member())
    labels = [getattr(c, "label", "") for c in screen.walk_children()]
    assert "Reroll" not in labels  # five buttons at most


async def test_an_old_movie_gets_its_details_once(cog):
    await cog.repo.add(1, Movie("tt1", "Alien", *[None] * 8), 7, "Ripley")
    screen = await hub(cog, "tt1")  # the autocomplete's pick
    assert "In space, no one can hear you scream." in layout_text(screen)
    assert (await cog.repo.get(1, "tt1")).details.director == "Ridley Scott"


async def test_opening_a_typed_title_or_an_unknown_one(cog):
    await save(cog, 2)
    screen = await hub(cog, "movie 01")
    assert layout_text(screen).startswith("## 🎬 Movie 01")
    await cog.list_movies.callback(cog, i := member(), "Nope")
    assert i.sent[0]["ephemeral"] and "isn't on this server's list" in (
        i.sent[0]["embed"].description
    )


async def test_autocomplete_suggests_saved_movies(cog):
    await save(cog, 3)
    choices = await cog.saved_autocomplete(in_server(), "movie 01")
    assert [(c.name, c.value) for c in choices] == [("Movie 01", "tt1")]


async def test_autocomplete_never_raises(cog, monkeypatch):
    async def broken(guild_id, current):
        raise RuntimeError("database gone")

    monkeypatch.setattr(cog.repo, "search_titles", broken)
    assert await cog.saved_autocomplete(in_server(), "a") == []
