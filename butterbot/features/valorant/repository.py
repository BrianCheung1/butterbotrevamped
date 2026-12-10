"""Saved Valorant players (the players table). Names and tags are stored lower-case."""

from butterbot.core.database import DatabaseManager

UPSERT = (
    "INSERT INTO players (name, tag, rank, elo, last_updated) "
    "VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP) "
    "ON CONFLICT(name, tag) DO UPDATE SET rank = excluded.rank, "
    "elo = excluded.elo, last_updated = CURRENT_TIMESTAMP"
)
COLUMNS = "name, tag, rank, elo, last_updated"


def _clean(name: str, tag: str) -> tuple[str, str]:
    return name.strip().lower(), tag.strip().lower()


class PlayerRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def _rows(self, sql: str, params=()) -> list[dict]:
        async with self._conn.execute(sql, params) as cursor:
            names = [c[0] for c in cursor.description]
            return [dict(zip(names, row)) for row in await cursor.fetchall()]

    async def save(self, name: str, tag: str, rank: str, elo: int) -> None:
        await self.save_many([(name, tag, rank, elo)])

    async def save_many(self, players: list[tuple[str, str, str, int]]) -> None:
        if not players:
            return
        rows = [(*_clean(n, t), rank, elo) for n, t, rank, elo in players]
        async with self.db.transaction():
            await self._conn.executemany(UPSERT, rows)

    async def delete(self, name: str, tag: str) -> bool:
        return bool(await self.delete_many([(name, tag)]))

    async def delete_many(
        self, players: list[tuple[str, str]]
    ) -> list[tuple[str, str]]:
        """Delete players; returns the ones that existed."""
        removed = []
        async with self.db.transaction():
            for name, tag in players:
                cursor = await self._conn.execute(
                    "DELETE FROM players WHERE name = ? AND tag = ?", _clean(name, tag)
                )
                if cursor.rowcount:
                    removed.append(_clean(name, tag))
        return removed

    async def all(self) -> list[dict]:
        """Every player with a known rank."""
        return await self._rows(
            f"SELECT {COLUMNS} FROM players WHERE rank IS NOT NULL AND elo IS NOT NULL"
        )

    async def search_names(self, prefix: str, limit: int = 25) -> list[str]:
        rows = await self._rows(
            "SELECT DISTINCT name FROM players WHERE name LIKE ? ESCAPE '\\' "
            "ORDER BY name LIMIT ?",
            (_like(prefix), limit),
        )
        return [r["name"] for r in rows]

    async def search_tags(self, name: str, prefix: str, limit: int = 25) -> list[str]:
        rows = await self._rows(
            "SELECT tag FROM players WHERE name = ? AND tag LIKE ? ESCAPE '\\' "
            "ORDER BY tag LIMIT ?",
            (name.strip().lower(), _like(prefix), limit),
        )
        return [r["tag"] for r in rows]


def _like(prefix: str) -> str:
    escaped = prefix.strip().lower().replace("\\", "\\\\")
    return escaped.replace("%", "\\%").replace("_", "\\_") + "%"
