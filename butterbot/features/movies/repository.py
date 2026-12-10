"""Each server's saved movies (the movies table)."""

from dataclasses import dataclass

from butterbot.core.database import DatabaseManager


@dataclass(frozen=True)
class SavedMovie:
    title: str
    imdb_id: str
    imdb_link: str
    added_by_id: int
    added_by_name: str
    added_at: str | None


def _like(prefix: str) -> str:
    escaped = prefix.strip().lower().replace("\\", "\\\\")
    return "%" + escaped.replace("%", "\\%").replace("_", "\\_") + "%"


class MovieRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def add(
        self,
        guild_id: int,
        title: str,
        imdb_id: str,
        imdb_link: str,
        added_by_id: int,
        added_by_name: str,
    ) -> bool:
        """Save a movie. False if the server already has it."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "INSERT INTO movies (guild_id, title, imdb_id, imdb_link, "
                "added_by_id, added_by_name) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(guild_id, imdb_id) DO NOTHING",
                (str(guild_id), title, imdb_id, imdb_link, str(added_by_id),
                 added_by_name),
            )  # fmt: skip
        return cursor.rowcount > 0

    async def for_guild(self, guild_id: int) -> list[SavedMovie]:
        async with self._conn.execute(
            "SELECT title, imdb_id, imdb_link, added_by_id, added_by_name, added_at "
            "FROM movies WHERE guild_id = ? ORDER BY title COLLATE NOCASE",
            (str(guild_id),),
        ) as cursor:
            rows = await cursor.fetchall()
        return [SavedMovie(r[0], r[1], r[2] or "", int(r[3]), r[4], r[5]) for r in rows]

    async def remove(self, guild_id: int, imdb_id: str) -> bool:
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "DELETE FROM movies WHERE guild_id = ? AND imdb_id = ?",
                (str(guild_id), imdb_id),
            )
        return cursor.rowcount > 0

    async def search_titles(
        self, guild_id: int, text: str, limit: int = 25
    ) -> list[tuple[str, str]]:
        """(title, imdb_id) of saved movies whose title contains the text."""
        async with self._conn.execute(
            "SELECT title, imdb_id FROM movies WHERE guild_id = ? "
            "AND lower(title) LIKE ? ESCAPE '\\' ORDER BY title COLLATE NOCASE LIMIT ?",
            (str(guild_id), _like(text), limit),
        ) as cursor:
            return [(r[0], r[1]) for r in await cursor.fetchall()]
