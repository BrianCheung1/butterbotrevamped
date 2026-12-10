"""Reads for /stats and /leaderboard."""

from butterbot.core.database import DatabaseManager

LEADERBOARDS = {
    "balance": (
        "SELECT user_id, balance FROM users WHERE balance > 0 ORDER BY balance DESC"
    ),
    "mining_level": (
        "SELECT user_id, mining_level, mining_xp FROM user_work_stats "
        "WHERE mining_level > 1 OR mining_xp > 0 "
        "ORDER BY mining_level DESC, mining_xp DESC"
    ),
    "fishing_level": (
        "SELECT user_id, fishing_level, fishing_xp FROM user_work_stats "
        "WHERE fishing_level > 1 OR fishing_xp > 0 "
        "ORDER BY fishing_level DESC, fishing_xp DESC"
    ),
    "bank_balance": (
        "SELECT user_id, bank_balance FROM user_bank_stats "
        "WHERE bank_balance > 0 ORDER BY bank_balance DESC"
    ),
}
LEADERBOARD_SIZE = 100


class StatsRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def _row(self, table: str, user_id: int) -> dict:
        await self.db._create_user_if_not_exists(user_id)
        async with self.db.connection.execute(
            f"SELECT * FROM {table} WHERE user_id = ?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row) if row else {}

    async def game_stats(self, user_id: int) -> dict:
        return await self._row("user_game_stats", user_id)

    async def work_stats(self, user_id: int) -> dict:
        return await self._row("user_work_stats", user_id)

    async def equipped(self, user_id: int) -> dict:
        return await self._row("user_equipped_tools", user_id)

    async def leaderboard(
        self, kind: str, member_ids: set[int] | None = None
    ) -> list[dict]:
        """Top 100 for `kind`, counting only `member_ids` when given (a server)."""
        query = LEADERBOARDS.get(kind)
        if query is None:
            raise ValueError("Invalid leaderboard type.")
        async with self.db.connection.execute(query) as cursor:
            rows = await cursor.fetchall()
        ranked = [
            dict(r) for r in rows if member_ids is None or r["user_id"] in member_ids
        ]
        return ranked[:LEADERBOARD_SIZE]
