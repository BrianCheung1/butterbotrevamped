"""Each server's saved movies (the movies table), their ratings
(movie_ratings) and where its movie board is (two guild_settings columns),
decision 0012."""

from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import parse_stored_time, to_db_time, utcnow
from butterbot.core.database import DatabaseManager
from butterbot.features.movies.api import Movie

DETAILS = (
    "year", "runtime", "genre", "director", "actors", "plot", "poster", "imdb_rating"
)  # fmt: skip
COLUMNS = (
    "m.title, m.imdb_id, m.imdb_link, m.added_by_id, m.added_by_name, m.added_at, "
    + ", ".join(f"m.{c}" for c in DETAILS)
    + ", m.watched_at, m.watched_by_id, m.watched_by_name, "
    "(SELECT avg(score) FROM movie_ratings r WHERE r.guild_id = m.guild_id "
    "AND r.imdb_id = m.imdb_id), "
    "(SELECT count(*) FROM movie_ratings r WHERE r.guild_id = m.guild_id "
    "AND r.imdb_id = m.imdb_id), m.added_note, m.watching_at, m.watching_by_name"
)
COMMENT_LIMIT = 120  # characters in a comment or note: 15 fit on a card


@dataclass(frozen=True)
class SavedMovie:
    title: str
    imdb_id: str
    imdb_link: str
    added_by_id: int
    added_by_name: str
    added_at: str | None
    details: Movie | None = None  # None: saved before details were kept
    watched_at: datetime | None = None
    watched_by_id: int | None = None
    watched_by_name: str | None = None
    average: float | None = None  # the server's mean rating
    ratings: int = 0
    added_note: str | None = None  # what the adder wrote about it
    watching_at: datetime | None = None  # Now watching since (not watched yet)
    watching_by_name: str | None = None

    @property
    def watching(self) -> bool:
        return self.watching_at is not None and self.watched_at is None


@dataclass(frozen=True)
class Rating:
    user_id: int
    user_name: str
    score: int
    comment: str | None = None


def _movie(row) -> SavedMovie:
    title, imdb_id = row[0], row[1]
    detail = row[6:14]
    details = (
        Movie(imdb_id, title, *detail[:7], rating=detail[7]) if any(detail) else None
    )
    watched, watching = row[14], row[20]
    return SavedMovie(
        title, imdb_id, row[2] or "", int(row[3]), row[4], row[5], details,
        parse_stored_time(watched) if watched else None,
        row[15], row[16], row[17], row[18], row[19],
        parse_stored_time(watching) if watching else None, row[21],
    )  # fmt: skip


def _details(movie: Movie) -> tuple:
    return (
        movie.year, movie.runtime, movie.genre, movie.director, movie.actors,
        movie.plot, movie.poster, movie.rating,
    )  # fmt: skip


class MovieRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def add(
        self,
        guild_id: int,
        movie: Movie,
        added_by_id: int,
        added_by_name: str,
        note: str | None = None,
    ) -> bool:
        """Save a movie with its details and the adder's note. False if the
        server already has it."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "INSERT INTO movies (guild_id, title, imdb_id, imdb_link, "
                f"added_by_id, added_by_name, added_note, {', '.join(DETAILS)}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(guild_id, imdb_id) DO NOTHING",
                (guild_id, movie.title, movie.imdb_id, movie.link, added_by_id,
                 added_by_name, note, *_details(movie)),
            )  # fmt: skip
        return cursor.rowcount > 0

    async def save_details(self, guild_id: int, movie: Movie) -> None:
        """Keep the details of a movie saved before they were (decision 0012)."""
        async with self.db.transaction():
            await self._conn.execute(
                f"UPDATE movies SET {', '.join(f'{c} = ?' for c in DETAILS)} "
                "WHERE guild_id = ? AND imdb_id = ?",
                (*_details(movie), guild_id, movie.imdb_id),
            )

    async def for_guild(self, guild_id: int) -> list[SavedMovie]:
        async with self._conn.execute(
            f"SELECT {COLUMNS} FROM movies m WHERE m.guild_id = ? "
            "ORDER BY m.title COLLATE NOCASE",
            (guild_id,),
        ) as cursor:
            return [_movie(r) for r in await cursor.fetchall()]

    async def get(self, guild_id: int, imdb_id: str) -> SavedMovie | None:
        async with self._conn.execute(
            f"SELECT {COLUMNS} FROM movies m WHERE m.guild_id = ? AND m.imdb_id = ?",
            (guild_id, imdb_id),
        ) as cursor:
            row = await cursor.fetchone()
        return _movie(row) if row else None

    async def remove(self, guild_id: int, imdb_id: str) -> bool:
        """Take a movie and its ratings off the list."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "DELETE FROM movies WHERE guild_id = ? AND imdb_id = ?",
                (guild_id, imdb_id),
            )
            await self._conn.execute(
                "DELETE FROM movie_ratings WHERE guild_id = ? AND imdb_id = ?",
                (guild_id, imdb_id),
            )
        return cursor.rowcount > 0

    async def set_watched(
        self,
        guild_id: int,
        imdb_id: str,
        when: datetime | None,
        by_id: int | None = None,
        by_name: str | None = None,
    ) -> bool:
        """Mark a movie watched at `when` by this person; None unmarks it.
        False if the movie is gone."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "UPDATE movies SET watched_at = ?, watched_by_id = ?, "
                "watched_by_name = ?, watching_at = NULL, watching_by_name = NULL "
                "WHERE guild_id = ? AND imdb_id = ?",
                (to_db_time(when) if when else None, by_id if when else None,
                 by_name if when else None, guild_id, imdb_id),
            )  # fmt: skip
        return cursor.rowcount > 0

    async def set_watching(
        self, guild_id: int, imdb_id: str, when: datetime | None, by_name: str = ""
    ) -> bool:
        """Mark a movie being watched now (None: not any more). False if it's
        gone, already watched, already on (starting) or not on (stopping)."""
        async with self.db.transaction():
            # Starting: only if nobody has (the first start stays);
            # stopping: only if it's on.
            on = "watching_at IS NULL" if when else "watching_at IS NOT NULL"
            cursor = await self._conn.execute(
                "UPDATE movies SET watching_at = ?, watching_by_name = ? "
                f"WHERE guild_id = ? AND imdb_id = ? AND watched_at IS NULL AND {on}",
                (to_db_time(when) if when else None, by_name if when else None,
                 guild_id, imdb_id),
            )  # fmt: skip
        return cursor.rowcount > 0

    async def set_watched_date(
        self, guild_id: int, imdb_id: str, when: datetime
    ) -> bool:
        """Change when a watched movie was watched, keeping who marked it."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "UPDATE movies SET watched_at = ? WHERE guild_id = ? "
                "AND imdb_id = ? AND watched_at IS NOT NULL",
                (to_db_time(when), guild_id, imdb_id),
            )
        return cursor.rowcount > 0

    async def set_note(self, guild_id: int, imdb_id: str, note: str | None) -> bool:
        """Change the adder's note (None removes it). False if it's gone."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "UPDATE movies SET added_note = ? WHERE guild_id = ? AND imdb_id = ?",
                (note, guild_id, imdb_id),
            )
        return cursor.rowcount > 0

    async def review(
        self,
        guild_id: int,
        imdb_id: str,
        user_id: int,
        user_name: str,
        score: int,
        comment: str | None,
    ) -> bool:
        """Save this person's score and comment (None clears it). False if
        the movie is gone."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "INSERT INTO movie_ratings (guild_id, imdb_id, user_id, user_name, "
                "score, comment, rated_at) SELECT ?, ?, ?, ?, ?, ?, ? WHERE EXISTS "
                "(SELECT 1 FROM movies WHERE guild_id = ? AND imdb_id = ?) "
                "ON CONFLICT(guild_id, imdb_id, user_id) DO UPDATE SET "
                "score = excluded.score, comment = excluded.comment, "
                "user_name = excluded.user_name, rated_at = excluded.rated_at",
                (guild_id, imdb_id, user_id, user_name, score, comment,
                 to_db_time(utcnow()), guild_id, imdb_id),
            )  # fmt: skip
        return cursor.rowcount > 0

    async def unrate(self, guild_id: int, imdb_id: str, user_id: int) -> bool:
        """Take this person's score and comment off a movie. False if they
        had none."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "DELETE FROM movie_ratings WHERE guild_id = ? AND imdb_id = ? "
                "AND user_id = ?",
                (guild_id, imdb_id, user_id),
            )
        return cursor.rowcount > 0

    async def ratings(self, guild_id: int, imdb_id: str) -> list[Rating]:
        """Everyone's score and comment for a movie, highest first."""
        async with self._conn.execute(
            "SELECT user_id, user_name, score, comment FROM movie_ratings "
            "WHERE guild_id = ? AND imdb_id = ? "
            "ORDER BY score DESC, user_name COLLATE NOCASE",
            (guild_id, imdb_id),
        ) as cursor:
            return [Rating(*r) for r in await cursor.fetchall()]

    async def board(self, guild_id: int) -> tuple[int, int] | None:
        """(channel id, message id) of the server's movie board, if posted."""
        async with self._conn.execute(
            "SELECT movie_board_channel_id, movie_board_message_id "
            "FROM guild_settings WHERE guild_id = ?",
            (guild_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return (row[0], row[1]) if row and row[0] and row[1] else None

    async def boarded_guilds(self) -> list[int]:
        """Every server with a movie board posted."""
        async with self._conn.execute(
            "SELECT guild_id FROM guild_settings WHERE movie_board_channel_id "
            "IS NOT NULL AND movie_board_message_id IS NOT NULL"
        ) as cursor:
            return [row[0] async for row in cursor]

    async def set_board(
        self, guild_id: int, channel_id: int | None, message_id: int | None
    ) -> None:
        """Remember the server's board (None, None: it's gone)."""
        async with self.db.transaction():
            await self._conn.execute(
                "INSERT INTO guild_settings (guild_id, movie_board_channel_id, "
                "movie_board_message_id) VALUES (?, ?, ?) ON CONFLICT(guild_id) "
                "DO UPDATE SET "
                "movie_board_channel_id = excluded.movie_board_channel_id, "
                "movie_board_message_id = excluded.movie_board_message_id",
                (guild_id, channel_id, message_id),
            )
