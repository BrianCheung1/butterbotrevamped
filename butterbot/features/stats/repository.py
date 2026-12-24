"""Reads for /stats and /leaderboard."""

from datetime import timedelta

from butterbot.core.clock import utcnow
from butterbot.core.database import DatabaseManager
from butterbot.core.places import placed
from butterbot.features.gambling.repository import GameRecords
from butterbot.features.gambling.rules import TREND_DAYS
from butterbot.features.lottery.rules import TICKET_PRICE

# Each player's lottery spending and winnings, from the tickets and winners.
LOTTERY_NET = (
    "SELECT user_id, SUM(spent) AS spent, SUM(won) AS won FROM ("
    f"SELECT user_id, tickets * {TICKET_PRICE} AS spent, 0 AS won "
    "FROM lottery_tickets UNION ALL "
    "SELECT user_id, 0, amount FROM lottery_winners) GROUP BY user_id"
)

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
        "+ COALESCE(h.total_loot_gained - h.total_loot_lost, 0) "
        "+ COALESCE(l.won - l.spent, 0) AS profit "
        "FROM user_game_stats g LEFT JOIN user_heist_stats h USING (user_id) "
        f"LEFT JOIN ({LOTTERY_NET}) l USING (user_id) "
        "WHERE g.rolls_played + g.blackjacks_played + g.slots_played "
        "+ COALESCE(h.heists_joined, 0) + COALESCE(l.spent + l.won, 0) > 0 "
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
    "lottery_winnings": (
        "SELECT user_id, SUM(amount) AS won, COUNT(*) AS jackpots "
        "FROM lottery_winners GROUP BY user_id ORDER BY won DESC"
    ),
    "bank_balance": (
        "SELECT user_id, bank_balance FROM user_bank_stats "
        "WHERE bank_balance > 0 ORDER BY bank_balance DESC"
    ),
}
LEADERBOARD_SIZE = 100
# What each board ranks by (its ORDER BY): rows with the same score share a place.
SCORES = {
    "balance": ("balance",),
    "mining_level": ("mining_level", "mining_xp"),
    "fishing_level": ("fishing_level", "fishing_xp"),
    "gambling_profit": ("profit",),
    "biggest_win": ("biggest_win",),
    "best_win_streak": ("best_win_streak",),
    "lottery_winnings": ("won",),
    "bank_balance": ("bank_balance",),
}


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

    async def lottery_stats(self, user_id: int) -> dict:
        """Tickets bought and used, draws entered, spending and jackpots won."""
        async with self.db.connection.execute(
            "SELECT COALESCE(SUM(tickets), 0), COALESCE(SUM(free_tickets), 0), "
            "COUNT(*) FROM lottery_tickets WHERE user_id = ?",
            (user_id,),
        ) as cursor:
            bought, free, draws = await cursor.fetchone()
        async with self.db.connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(amount), 0), COALESCE(MAX(amount), 0), "
            "MAX(draw_date) FROM lottery_winners WHERE user_id = ?",
            (user_id,),
        ) as cursor:
            jackpots, won, biggest, last_win = await cursor.fetchone()
        return {
            "tickets_bought": bought,
            "free_tickets_used": free,
            "draws_entered": draws,
            "spent": bought * TICKET_PRICE,
            "jackpots_won": jackpots,
            "total_won": won,
            "biggest_win": biggest,
            "last_win_date": last_win,
        }

    async def records(self, user_id: int) -> dict:
        """Records, plus the last TREND_DAYS days of (played_at, net) as `recent`."""
        records = GameRecords(self.db)
        row = await records.get(user_id)
        since = utcnow() - timedelta(days=TREND_DAYS)
        return row | {"recent": await records.recent(user_id, since)}

    async def leaderboard(
        self, kind: str, member_ids: set[int] | None = None
    ) -> list[dict]:
        """Top 100 for `kind`, counting only `member_ids` when given (a server),
        each with its "place" (the same score shares one)."""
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
        columns = SCORES[kind]
        return placed(ranked, lambda row: tuple(row[c] for c in columns))
