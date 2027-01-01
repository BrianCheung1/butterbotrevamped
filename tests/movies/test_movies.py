"""OMDb client (with a fake HTTP session) and the movies table."""

from datetime import UTC, datetime

import pytest

from butterbot.features.movies.api import (
    Movie,
    MovieNotFound,
    MoviesNotConfigured,
    OmdbClient,
    OmdbUnavailable,
    parse_movie,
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


def test_possessive_adds_apostrophes():
    from butterbot.features.movies.api import possessive

    assert possessive("shadows edge") == "shadow's edge"
    assert possessive("The Shadow's Edge") == "The Shadow's Edge"
    assert possessive("us") == "us"  # too short to be one


async def test_find_tries_the_apostrophe_and_imdb_links(monkeypatch):
    from butterbot.features.movies.api import SearchResult

    api, _ = client(FakeResponse(200, SEARCH))
    asked = []

    async def search(query):
        asked.append(query)
        if query == "shadows edge":
            return [SearchResult("tt9", "The Edge of the Shadows", "2022")]
        if query == "shadow's edge":
            return [
                SearchResult("tt1", "The Shadow's Edge", "2025"),
                SearchResult("tt9", "The Edge of the Shadows", "2022"),
            ]
        raise MovieNotFound("Movie not found!")  # fmt: skip

    monkeypatch.setattr(api, "search", search)
    found = await api.find("shadows edge")
    assert [r.imdb_id for r in found] == ["tt9", "tt1"]  # typed first, no repeats
    assert asked == ["shadows edge", "shadow's edge"]
    asked.clear()
    with pytest.raises(MovieNotFound):
        await api.find("zzz")
    assert asked == ["zzz"]  # nothing to add an apostrophe to

    async def details(imdb_id):
        assert imdb_id == "tt1375666"
        return parse_movie(DETAILS)

    monkeypatch.setattr(api, "details", details)
    [linked] = await api.find("https://www.imdb.com/title/tt1375666/?ref_=nv")
    assert (linked.imdb_id, linked.title, linked.year) == (
        "tt1375666",
        "Inception",
        "2010",
    )


# ---------------- Repository ----------------


@pytest.fixture
async def repo(db):
    return MovieRepository(db)


def film(title, imdb_id, **details) -> Movie:
    fields = dict.fromkeys(
        ("year", "runtime", "genre", "director", "actors", "plot", "poster", "rating")
    )
    return Movie(imdb_id, title, **{**fields, **details})


async def add(repo, guild, title, imdb_id, **details):
    return await repo.add(guild, film(title, imdb_id, **details), 7, "bob")


async def test_add_list_remove(repo):
    assert await add(repo, 1, "zodiac", "tt2", year="2007", rating="7.7")
    assert await add(repo, 1, "Alien", "tt1")
    assert not await add(repo, 1, "Alien", "tt1")
    assert await add(repo, 2, "Alien", "tt1")  # servers are separate
    movies = await repo.for_guild(1)
    assert [m.title for m in movies] == ["Alien", "zodiac"]
    assert movies[0].added_by_id == 7 and movies[0].added_at
    assert movies[0].details is None  # nothing known about it
    assert movies[1].details.year == "2007" and movies[1].details.rating == "7.7"
    assert movies[1].imdb_link == "https://www.imdb.com/title/tt2/"
    assert await repo.remove(1, "tt1")
    assert not await repo.remove(1, "tt1")
    assert [m.title for m in await repo.for_guild(2)] == ["Alien"]


async def test_details_saved_later(repo):
    await add(repo, 1, "Alien", "tt1")
    await repo.save_details(1, film("Alien", "tt1", plot="Space.", poster="p.jpg"))
    saved = await repo.get(1, "tt1")
    assert saved.details.plot == "Space." and saved.details.poster == "p.jpg"
    assert await repo.get(1, "tt9") is None


async def test_watched_and_its_date(repo):
    await add(repo, 1, "Alien", "tt1")
    when = datetime(2026, 12, 20, 21, tzinfo=UTC)
    assert not await repo.set_watched_date(1, "tt1", when)  # not watched yet
    assert await repo.set_watched(1, "tt1", when, 8, "amy")
    saved = await repo.get(1, "tt1")
    assert (saved.watched_at, saved.watched_by_id, saved.watched_by_name) == (
        when, 8, "amy",
    )  # fmt: skip
    earlier = datetime(2026, 12, 1, 12, tzinfo=UTC)
    assert await repo.set_watched_date(1, "tt1", earlier)
    saved = await repo.get(1, "tt1")
    assert saved.watched_at == earlier and saved.watched_by_name == "amy"
    assert await repo.set_watched(1, "tt1", None)
    saved = await repo.get(1, "tt1")
    assert saved.watched_at is saved.watched_by_id is saved.watched_by_name is None
    assert not await repo.set_watched(1, "tt9", when)


async def test_ratings_average_change_and_go_with_the_movie(repo):
    await add(repo, 1, "Alien", "tt1")
    assert await repo.review(1, "tt1", 7, "bob", 6, None)
    assert await repo.review(1, "tt1", 8, "amy", 9, None)
    assert await repo.review(1, "tt1", 7, "Bob", 8, None)  # changed, not added
    assert [(r.user_name, r.score) for r in await repo.ratings(1, "tt1")] == [
        ("amy", 9), ("Bob", 8),
    ]  # fmt: skip
    saved = await repo.get(1, "tt1")
    assert saved.average == 8.5 and saved.ratings == 2
    assert not await repo.review(1, "tt9", 7, "bob", 5, None)  # no such movie
    assert not await repo.review(2, "tt1", 7, "bob", 5, None)  # another server
    await repo.remove(1, "tt1")
    await add(repo, 1, "Alien", "tt1")
    assert await repo.ratings(1, "tt1") == []  # removed with the movie


async def test_boards_are_remembered_one_a_person(repo):
    assert await repo.boards(1) == []
    assert await repo.add_board(1, 10, 20, owner_id=7) == []
    assert await repo.add_board(1, 11, 21, owner_id=8) == []
    [replaced] = await repo.add_board(1, 12, 22, owner_id=7)
    assert replaced.message_id == 20
    assert [(b.message_id, b.owner_id) for b in await repo.boards(1)] == [
        (21, 8), (22, 7),
    ]  # fmt: skip
    await repo.set_pages(22, {"watching": 0, "to_watch": 2, "watched": 1})
    assert (await repo.board_at(22)).pages["to_watch"] == 2
    await repo.drop_board(22)
    assert await repo.board_at(22) is None
    assert [b.guild_id for b in await repo.boards()] == [1]


def test_error_text_explains_key_and_limit_problems():
    from butterbot.features.movies.views import error_text

    assert "invalid key" in error_text(OmdbUnavailable("Invalid API key!"))
    assert "today" in error_text(OmdbUnavailable("Request limit reached!"))
    assert "isn't responding" in error_text(OmdbUnavailable("HTTP 500"))
    assert "inception" in error_text(MovieNotFound("x"), "inception")
