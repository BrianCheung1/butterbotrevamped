"""Lottery tickets and draws. Paying for tickets and paying the winner each
happen in one transaction with the record of it."""

from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import from_db_time, to_db_time
from butterbot.core.database import DatabaseManager
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.lottery import rules


class TicketLimit(EconomyError):
    def __init__(self) -> None:
        super().__init__(
            f"You have the most tickets allowed ({rules.MAX_TICKETS}) for today's "
            "draw. Try again after midnight UTC."
        )


@dataclass(frozen=True)
class Draw:
    draw_date: str
    winner_id: int
    pot: int
    tickets: int
    players: int
    drawn_at: datetime


class LotteryRepository:
    def __init__(self, db: DatabaseManager, economy: EconomyRepository) -> None:
        self.db = db
        self.economy = economy

    @property
    def _conn(self):
        return self.db.connection

    async def _one(self, sql: str, params: tuple = ()):
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def entries(self, draw_date: str) -> list[tuple[int, int]]:
        """(user_id, tickets) for a draw."""
        async with self._conn.execute(
            "SELECT user_id, tickets FROM lottery_tickets WHERE draw_date = ? "
            "ORDER BY user_id",
            (draw_date,),
        ) as cursor:
            return [tuple(r) for r in await cursor.fetchall()]

    async def tickets(self, draw_date: str, user_id: int) -> int:
        row = await self._one(
            "SELECT tickets FROM lottery_tickets WHERE draw_date = ? AND user_id = ?",
            (draw_date, user_id),
        )
        return row[0] if row else 0

    async def buy(self, user_id: int, count: int, draw_date: str) -> tuple[int, int]:
        """Buy up to `count` tickets, stopping at the limit. Returns
        (tickets now held for this draw, wallet after)."""
        await self.economy._ensure(user_id)
        async with self.db.transaction():
            owned = await self.tickets(draw_date, user_id)
            count = rules.can_buy(owned, count)
            if count <= 0:
                raise TicketLimit()
            wallet = await self.economy.debit_wallet(
                user_id, count * rules.TICKET_PRICE
            )
            await self._conn.execute(
                "INSERT INTO lottery_tickets (draw_date, user_id, tickets) "
                "VALUES (?, ?, ?) ON CONFLICT(draw_date, user_id) "
                "DO UPDATE SET tickets = tickets + excluded.tickets",
                (draw_date, user_id, count),
            )
        return owned + count, wallet

    async def undrawn(self, before: str) -> list[str]:
        """Draw dates before `before` that have tickets but no result yet."""
        async with self._conn.execute(
            "SELECT DISTINCT draw_date FROM lottery_tickets WHERE draw_date < ? "
            "AND draw_date NOT IN (SELECT draw_date FROM lottery_draws) "
            "ORDER BY draw_date",
            (before,),
        ) as cursor:
            return [r[0] for r in await cursor.fetchall()]

    async def settle(
        self, draw_date: str, winner_id: int, entries: list[tuple[int, int]], now
    ) -> Draw | None:
        """Pay the winner and record the draw, once. None if it was already drawn."""
        total = sum(tickets for _, tickets in entries)
        won = rules.pot(total)
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "INSERT OR IGNORE INTO lottery_draws "
                "(draw_date, winner_id, pot, tickets, players, drawn_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (draw_date, winner_id, won, total, len(entries), to_db_time(now)),
            )
            if cursor.rowcount == 0:
                return None
            await self.economy.credit_wallet(winner_id, won)
        return Draw(draw_date, winner_id, won, total, len(entries), now)

    async def last_draw(self) -> Draw | None:
        row = await self._one(
            "SELECT draw_date, winner_id, pot, tickets, players, drawn_at "
            "FROM lottery_draws ORDER BY draw_date DESC LIMIT 1"
        )
        if row is None:
            return None
        return Draw(*row[:5], from_db_time(row[5]))
