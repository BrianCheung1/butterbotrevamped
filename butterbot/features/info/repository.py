"""All-time command use, for /bot-stats."""

from dataclasses import dataclass

from butterbot.core.clock import to_db_time, utcnow
from butterbot.core.database import DatabaseManager


@dataclass
class UsageTotals:
    uses: int
    errors: int
    top: list[tuple[str, int]]  # (command, uses), most used first


class CommandUsageRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def record(self, name: str, error: bool = False) -> None:
        async with self.db.transaction():
            await self.db.connection.execute(
                "INSERT INTO command_usage (name, uses, errors, last_used) "
                "VALUES (?, 1, ?, ?) ON CONFLICT(name) DO UPDATE SET "
                "uses = uses + 1, errors = errors + excluded.errors, "
                "last_used = excluded.last_used",
                (name, int(error), to_db_time(utcnow())),
            )

    async def totals(self, top: int = 10) -> UsageTotals:
        conn = self.db.connection
        async with conn.execute(
            "SELECT COALESCE(SUM(uses), 0), COALESCE(SUM(errors), 0) FROM command_usage"
        ) as cursor:
            uses, errors = await cursor.fetchone()
        async with conn.execute(
            "SELECT name, uses FROM command_usage ORDER BY uses DESC, name LIMIT ?",
            (top,),
        ) as cursor:
            rows = [(name, count) for name, count in await cursor.fetchall()]
        return UsageTotals(uses, errors, rows)
