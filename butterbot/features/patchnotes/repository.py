"""Which CHANGELOG.md versions were already announced."""

from butterbot.core.clock import to_db_time, utcnow
from butterbot.core.database import DatabaseManager


class PatchNoteRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def announced(self) -> set[str]:
        async with self.db.connection.execute(
            "SELECT version FROM patch_releases"
        ) as cursor:
            return {row[0] for row in await cursor.fetchall()}

    async def record(self, versions: list[str]) -> None:
        now = to_db_time(utcnow())
        async with self.db.transaction():
            await self.db.connection.executemany(
                "INSERT OR IGNORE INTO patch_releases (version, announced_at) "
                "VALUES (?, ?)",
                [(v, now) for v in versions],
            )
