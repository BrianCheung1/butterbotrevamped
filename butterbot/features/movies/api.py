"""OMDb (https://www.omdbapi.com) movie search and details."""

import os
import re
from dataclasses import dataclass

import aiohttp

from butterbot.core.cache import TTLCache
from butterbot.core.logger import setup_logger

logger = setup_logger("MoviesAPI")

IMDB_ID = re.compile(r"\btt\d{7,9}\b")  # in an IMDb link or on its own

OMDB_URL = "https://www.omdbapi.com/"
SEARCH_TTL = 3600
DETAILS_TTL = 86400


class MoviesError(Exception):
    """Base for errors shown to the user."""


class MoviesNotConfigured(MoviesError):
    pass


class MovieNotFound(MoviesError):
    pass


class OmdbUnavailable(MoviesError):
    pass


def _value(data: dict, key: str) -> str | None:
    """OMDb writes 'N/A' for missing fields."""
    value = (data.get(key) or "").strip()
    return None if value in ("", "N/A") else value


@dataclass(frozen=True)
class SearchResult:
    imdb_id: str
    title: str
    year: str


@dataclass(frozen=True)
class Movie:
    imdb_id: str
    title: str
    year: str | None
    runtime: str | None
    genre: str | None
    director: str | None
    actors: str | None
    plot: str | None
    poster: str | None
    rating: str | None

    @property
    def link(self) -> str:
        return imdb_link(self.imdb_id)


def imdb_link(imdb_id: str) -> str:
    return f"https://www.imdb.com/title/{imdb_id}/"


def possessive(title: str) -> str:
    """The title with words ending in s written with an apostrophe
    ("shadows edge" -> "shadow's edge"), as titles often are."""
    return re.sub(r"\b([A-Za-z]{3,})s\b(?!')", r"\1's", title)


def parse_search(data: dict) -> list[SearchResult]:
    return [
        SearchResult(r["imdbID"], r.get("Title") or "Unknown", r.get("Year") or "?")
        for r in data.get("Search") or []
        if r.get("imdbID")
    ]


def parse_movie(data: dict) -> Movie:
    return Movie(
        imdb_id=data["imdbID"],
        title=_value(data, "Title") or "Unknown",
        year=_value(data, "Year"),
        runtime=_value(data, "Runtime"),
        genre=_value(data, "Genre"),
        director=_value(data, "Director"),
        actors=_value(data, "Actors"),
        plot=_value(data, "Plot"),
        poster=_value(data, "Poster"),
        rating=_value(data, "imdbRating"),
    )


class OmdbClient:
    def __init__(self, api_key: str | None = None, session=None) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("OMDBAPI_KEY")
        self._session = session
        self._own_session = session is None
        self.cache = TTLCache(500)

    @property
    def configured(self) -> bool:
        return bool((self.api_key or "").strip())

    async def close(self) -> None:
        if self._own_session and self._session is not None:
            await self._session.close()
            self._session = None

    def _get_session(self):
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=10)
            )
        return self._session

    async def _get(self, params: dict, key: str, ttl: int) -> dict:
        if not self.configured:
            raise MoviesNotConfigured("OMDBAPI_KEY is not set")
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        try:
            async with self._get_session().get(
                OMDB_URL, params={**params, "apikey": self.api_key}
            ) as response:
                try:
                    data = await response.json(content_type=None)
                except ValueError:
                    data = {}
                status = response.status
        except (aiohttp.ClientError, TimeoutError) as e:
            raise OmdbUnavailable(str(e) or type(e).__name__) from e
        if status == 200 and data.get("Response") == "True":
            self.cache.set(key, data, ttl)
            return data
        error = data.get("Error") or f"HTTP {status}"
        if status == 200 and "not found" in error.lower():
            raise MovieNotFound(error)
        # Bad key or daily limit reached come back as 401.
        logger.error(f"OMDb error {status}: {error}")
        raise OmdbUnavailable(error)

    async def search(self, title: str) -> list[SearchResult]:
        title = " ".join(title.split())
        data = await self._get(
            {"s": title, "type": "movie"}, f"s:{title.lower()}", SEARCH_TTL
        )
        return parse_search(data)

    async def find(self, text: str) -> list[SearchResult]:
        """What a player typed in Add a movie: an IMDb link or id finds that
        movie; a title is searched as typed and with apostrophes ("shadows
        edge" also as "shadow's edge": OMDb only matches whole words), the
        typed one's results first."""
        if found := IMDB_ID.search(text):
            movie = await self.details(found[0])
            return [SearchResult(movie.imdb_id, movie.title, movie.year or "?")]
        results: dict[str, SearchResult] = {}
        missing = None
        for query in dict.fromkeys((text, possessive(text))):
            try:
                for result in await self.search(query):
                    results.setdefault(result.imdb_id, result)
            except MovieNotFound as e:
                missing = e
        if not results and missing:
            raise missing
        return list(results.values())

    async def details(self, imdb_id: str) -> Movie:
        data = await self._get(
            {"i": imdb_id, "plot": "short"}, f"i:{imdb_id}", DETAILS_TTL
        )
        return parse_movie(data)
