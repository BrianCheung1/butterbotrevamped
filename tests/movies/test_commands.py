"""/movie add (search, pick, save, back), /movie list and its autocomplete,
run end to end with a fake movie database."""

from types import SimpleNamespace

import pytest

from butterbot.features.movies.api import Movie, MovieNotFound, OmdbUnavailable
from butterbot.features.movies.api import SearchResult as Result
from butterbot.features.movies.cog import Movies
from tests.fakes import FakeBot, FakeInteraction, FakeUser, layout_text, pick, press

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
    assert "**Alien** (1979)" in reply["embed"].description
    assert reply["view"].owner_id == 7


async def test_pick_save_and_back(cog):
    view = (await search(cog)).followups[0]["view"]
    await pick(view, "tt1", p := in_server())
    card = p.edits[0]["embed"]
    assert card.title == "🎬 Alien" and card.thumbnail.url == "https://img/alien.jpg"
    fields = {f.name: f.value for f in card.fields}
    assert fields["⭐ IMDb"] == "8.5/10" and fields["🎥 Director"] == "Ridley Scott"

    await press(view, "Save to server list", s := in_server())
    assert "Saved by" in {f.name: f.value for f in s.edits[0]["embed"].fields}["Status"]
    assert [m.title for m in await cog.repo.for_guild(1)] == ["Alien"]
    saved = next(c for c in view.children if getattr(c, "label", "") == "Saved")
    assert saved.disabled

    await press(view, "Back to results", b := in_server())
    assert b.edits[0]["embed"].title.startswith("🎬 Results for")
    await pick(view, "tt1", in_server())
    await press(view, "Save to server list", again := in_server())
    status = {f.name: f.value for f in again.edits[0]["embed"].fields}["Status"]
    assert "Already on this server's list" in status
    assert len(await cog.repo.for_guild(1)) == 1


async def test_a_movie_that_fails_to_load_is_refused_privately(cog):
    view = (await search(cog)).followups[0]["view"]
    cog.api.error = OmdbUnavailable("down")
    await pick(view, "tt1", p := in_server())
    [refusal] = p.sent or p.followups
    assert refusal["ephemeral"] and "Couldn't load that movie" in (
        refusal["embed"].description
    )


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
    from butterbot.features.movies.views import movie_embed

    bare = Movie("tt9", "Unknown", None, None, None, None, None, None, None, None)
    embed = movie_embed(bare)
    assert embed.description == "No plot available." and not embed.fields


# ---------------- /movie list and autocomplete ----------------


async def save(cog, n: int) -> None:
    for k in range(n):
        await cog.repo.add(
            1, f"Movie {k:02}", f"tt{k}", f"https://imdb/{k}", 7, "Ripley"
        )


async def test_an_empty_list_says_how_to_add_one(cog):
    await cog.list_movies.callback(cog, i := in_server())
    screen = i.sent[0]["view"]
    assert "`/movie add`" in layout_text(screen)
    assert "0 movies" in layout_text(screen)
    assert not [c for c in screen.walk_children() if hasattr(c, "label")]
    assert screen.is_finished()  # nothing to press: it holds no panel slot


async def test_the_list_pages_five_at_a_time(cog):
    await save(cog, 7)
    await cog.list_movies.callback(cog, i := in_server())
    [reply] = i.sent
    text = layout_text(screen := reply["view"])
    assert "## 🍿 Nostromo's movie list" in text and "Movie 00" in text
    assert "Page 1/2 • 7 movies" in text
    assert not screen.is_finished()
    await press(screen, "Next", n := in_server())
    text = layout_text(n.edits[0]["view"])
    assert "Movie 05" in text and "added by Ripley" in text


async def test_autocomplete_suggests_saved_movies(cog):
    await save(cog, 3)
    choices = await cog.saved_autocomplete(in_server(), "movie 01")
    assert [(c.name, c.value) for c in choices] == [("Movie 01", "tt1")]


async def test_autocomplete_never_raises(cog, monkeypatch):
    async def broken(guild_id, current):
        raise RuntimeError("database gone")

    monkeypatch.setattr(cog.repo, "search_titles", broken)
    assert await cog.saved_autocomplete(in_server(), "a") == []
