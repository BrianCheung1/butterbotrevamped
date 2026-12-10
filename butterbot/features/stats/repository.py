"""Reads for /stats and /leaderboard."""

from datetime import timedelta

from butterbot.core.clock import utcnow
from butterbot.core.database import DatabaseManager
from butterbot.features.gambling.records import TREND_DAYS, GameRecords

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
    "gambling_profit": (
        "SELECT g.user_id, "
        "g.rolls_total_won - g.rolls_total_lost + g.blackjacks_total_won "
        "- g.blackjacks_total_lost + g.slots_total_won - g.slots_total_lost "
        "+ COALESCE(h.total_loot_gained - h.total_loot_lost, 0) AS profit "
        "FROM user_game_stats g LEFT JOIN user_heist_stats h USING (user_id) "
        "WHERE g.rolls_played + g.blackjacks_played + g.slots_played "
        "+ COALESCE(h.heists_joined, 0) > 0 "
        "ORDER BY profit DESC"
    ),
    "biggest_win": (
        "SELECT user_id, biggest_win, biggest_win_game FROM game_records "
        "WHERE biggest_win > 0 ORDER BY biggest_win DESC"
    ),
    "best_win_streak": (
        "SELECT user_id, best_win_streak FROM game_records "
        "WHERE best_win_streak > 0 ORDER BY best_win_streak DESC"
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

    async def heist_stats(self, user_id: int) -> dict:
        return await self._row("user_heist_stats", user_id)

    async def steal_stats(self, user_id: int) -> dict:
        return await self._row("user_steal_stats", user_id)

    async def records(self, user_id: int) -> dict:
        """Records, plus the last TREND_DAYS days of (played_at, net) as `recent`."""
        records = GameRecords(self.db)
        row = await records.get(user_id)
        since = utcnow() - timedelta(days=TREND_DAYS)
        return row | {"recent": await records.recent(user_id, since)}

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
        ][:LEADERBOARD_SIZE]
        async with self.db.connection.execute(
            "SELECT user_id, title_key FROM user_titles WHERE shown = 1"
        ) as cursor:
            shown = dict(await cursor.fetchall())
        for row in ranked:
            row["title"] = shown.get(row["user_id"])
        return ranked
