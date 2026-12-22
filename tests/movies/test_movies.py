"""OMDb client (with a fake HTTP session) and the movies table."""

import pytest

from butterbot.features.movies.api import (
    MovieNotFound,
    MoviesNotConfigured,
    OmdbClient,
    OmdbUnavailable,
)
from butterbot.features.movies.repository import MovieRepository

SEARCH = {
    "Search": [
        {"Title": "Inception", "Year": "2010", "imdbID": "tt1375666", "Type": "movie"},
        {"Title": "Inception: The Cobol Job", "Year": "2010", "imdbID": "tt5295894"},
        {"Title": "No id"},
    ],
    "Response": "True",
}
DETAILS = {
    "Title": "Inception",
    "Year": "2010",
    "Runtime": "148 min",
    "Genre": "Action, Adventure, Sci-Fi",
    "Director": "Christopher Nolan",
    "Actors": "Leonardo DiCaprio",
    "Plot": "A thief who steals corporate secrets...",
    "Poster": "N/A",
    "imdbRating": "8.8",
    "imdbID": "tt1375666",
    "Response": "True",
}


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self.body = body

    async def json(self, content_type=None):
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, answer):
        self.answer = answer
        self.requests = []

    def get(self, url, params=None):
        self.requests.append((url, params))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    async def close(self):
        pass


def client(answer, key="k"):
    session = FakeSession(answer)
    return OmdbClient(api_key=key, session=session), session


async def test_search_parses_results_and_caches():
    api, session = client(FakeResponse(200, SEARCH))
    results = await api.search("  Inception ")
    assert [(r.imdb_id, r.title, r.year) for r in results] == [
        ("tt1375666", "Inception", "2010"),
        ("tt5295894", "Inception: The Cobol Job", "2010"),
    ]
    await api.search("inception")
    assert len(session.requests) == 1
    url, params = session.requests[0]
    assert url.startswith("https://")
    assert params == {"s": "Inception", "type": "movie", "apikey": "k"}


async def test_details_turn_na_into_none():
    api, _ = client(FakeResponse(200, DETAILS))
    movie = await api.details("tt1375666")
    assert movie.title == "Inception" and movie.rating == "8.8"
    assert movie.poster is None
    assert movie.link == "https://www.imdb.com/title/tt1375666/"


async def test_not_found():
    api, _ = client(
        FakeResponse(200, {"Response": "False", "Error": "Movie not found!"})
    )
    with pytest.raises(MovieNotFound):
        await api.search("zzzz")


@pytest.mark.parametrize(
    "answer",
    [
        FakeResponse(401, {"Response": "False", "Error": "Invalid API key!"}),
        FakeResponse(401, {"Response": "False", "Error": "Request limit reached!"}),
        FakeResponse(500, {}),
        TimeoutError(),
    ],
)
async def test_unavailable(answer):
    api, _ = client(answer)
    with pytest.raises(OmdbUnavailable):
        await api.search("x")


async def test_no_key_makes_no_request():
    api, session = client(FakeResponse(200, SEARCH), key=" ")
    with pytest.raises(MoviesNotConfigured):
        await api.search("x")
    assert session.requests == []


# ---------------- Repository ----------------


@pytest.fixture
async def repo(db):
    return MovieRepository(db)


async def add(repo, guild, title, imdb_id):
    return await repo.add(guild, title, imdb_id, f"https://imdb/{imdb_id}", 7, "bob")


async def test_add_list_remove(repo):
    assert await add(repo, 1, "zodiac", "tt2")
    assert await add(repo, 1, "Alien", "tt1")
    assert not await add(repo, 1, "Alien", "tt1")
    assert await add(repo, 2, "Alien", "tt1")  # servers are separate
    movies = await repo.for_guild(1)
    assert [m.title for m in movies] == ["Alien", "zodiac"]
    assert movies[0].added_by_id == 7 and movies[0].added_at
    assert await repo.remove(1, "tt1")
    assert not await repo.remove(1, "tt1")
    assert [m.title for m in await repo.for_guild(2)] == ["Alien"]


async def test_search_titles_escapes_wildcards(repo):
    await add(repo, 1, "100% Wolf", "tt1")
    await add(repo, 1, "Wolf_Man", "tt2")
    await add(repo, 1, "Wolfwalkers", "tt3")
    assert await repo.search_titles(1, "%") == [("100% Wolf", "tt1")]
    assert await repo.search_titles(1, "f_m") == [("Wolf_Man", "tt2")]
    assert len(await repo.search_titles(1, "WOLF")) == 3
    assert await repo.search_titles(2, "wolf") == []


def test_error_text_explains_key_and_limit_problems():
    from butterbot.features.movies.cog import error_text

    assert "invalid key" in error_text(OmdbUnavailable("Invalid API key!"))
    assert "today" in error_text(OmdbUnavailable("Request limit reached!"))
    assert "isn't responding" in error_text(OmdbUnavailable("HTTP 500"))
    assert "inception" in error_text(MovieNotFound("x"), "inception")


# ---------------- /movie remove ----------------


class Perms:
    def __init__(self, mod: bool) -> None:
        self.moderate_members = mod


async def try_remove(db, user_id: int, mod: bool = False):
    from types import SimpleNamespace

    from butterbot.features.movies.cog import Movies
    from tests.fakes import FakeInteraction, FakeUser

    repo = MovieRepository(db)
    await add(repo, 1, "Alien", "tt1")  # added by user 7
    cog = Movies.__new__(Movies)
    cog.repo = repo
    i = FakeInteraction(FakeUser(user_id))
    member = SimpleNamespace(guild_permissions=Perms(mod))
    i.guild = SimpleNamespace(get_member=lambda _id: member, name="Server")
    i.guild_id = 1
    i.client = SimpleNamespace(owner_id=None)
    await Movies.remove.callback(cog, i, "tt1")
    return i, [m.title for m in await repo.for_guild(1)]


async def test_only_the_adder_or_a_mod_can_remove_a_movie(db):
    i, left = await try_remove(db, user_id=8)
    assert left == ["Alien"] and i.sent[-1]["ephemeral"]
    assert "Only bob (who added it) or a mod" in i.sent[-1]["embed"].description


@pytest.mark.parametrize("user_id, mod", [(7, False), (8, True), (1, False)])
async def test_adder_mod_and_bot_owner_can_remove(db, user_id, mod):
    _, left = await try_remove(db, user_id, mod)
    assert left == []


async def test_a_movie_someone_just_removed_is_not_removed_twice(db, monkeypatch):
    async def gone(self, guild_id, imdb_id):
        return False  # another remove got there first

    monkeypatch.setattr(MovieRepository, "remove", gone)
    i, _ = await try_remove(db, user_id=7)
    assert i.sent[-1]["ephemeral"]
    assert "already off the list" in i.sent[-1]["embed"].description
