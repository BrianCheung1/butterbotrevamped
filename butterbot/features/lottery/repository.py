"""Lottery tickets, draws and the jackpot. Paying for tickets and paying the
winner each happen in one transaction with the record of it."""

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
            f"You've bought the most tickets allowed ({rules.MAX_TICKETS}) for "
            "today's draw. Try again after midnight UTC."
        )


class NoFreeTickets(EconomyError):
    def __init__(self) -> None:
        super().__init__(
            "You don't have any saved free tickets. Claim `/daily` to get one."
        )


class FreeTicketLimit(EconomyError):
    def __init__(self) -> None:
        super().__init__(
            f"You've used the most free tickets allowed ({rules.MAX_FREE_PER_DRAW}) "
            "in tonight's draw. The rest stay saved for another night."
        )


@dataclass(frozen=True)
class Entry:
    user_id: int
    paid: int
    free: int

    @property
    def tickets(self) -> int:
        return self.paid + self.free


@dataclass(frozen=True)
class Draw:
    draw_date: str
    winner_id: int
    prize: int  # the nightly prize
    tickets: int
    players: int
    drawn_at: datetime
    jackpot: int = 0  # won on top of the prize; 0 if it wasn't hit

    @property
    def total(self) -> int:
        return self.prize + self.jackpot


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

    async def entries(self, draw_date: str) -> list[Entry]:
        async with self._conn.execute(
            "SELECT user_id, tickets, free_tickets FROM lottery_tickets "
            "WHERE draw_date = ? ORDER BY user_id",
            (draw_date,),
        ) as cursor:
            return [Entry(*r) for r in await cursor.fetchall()]

    async def buy(self, user_id: int, count: int, draw_date: str) -> tuple[int, int]:
        """Buy up to `count` tickets, stopping at the limit. Returns
        (tickets bought for this draw, wallet after)."""
        await self.economy._ensure(user_id)
        async with self.db.transaction():
            row = await self._one(
                "SELECT tickets FROM lottery_tickets "
                "WHERE draw_date = ? AND user_id = ?",
                (draw_date, user_id),
            )
            owned = row[0] if row else 0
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

    async def saved_tickets(self, user_id: int) -> int:
        row = await self._one(
            "SELECT saved FROM lottery_saved_tickets WHERE user_id = ?", (user_id,)
        )
        return row[0] if row else 0

    async def save_free_ticket(self, user_id: int, date: str) -> bool:
        """The /daily ticket, saved for later: one a day. False if today's was
        already given."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "INSERT INTO lottery_saved_tickets (user_id, saved, last_given) "
                "VALUES (?, 1, ?) ON CONFLICT(user_id) DO UPDATE SET "
                "saved = saved + 1, last_given = excluded.last_given "
                "WHERE last_given IS NULL OR last_given != excluded.last_given",
                (user_id, date),
            )
        return cursor.rowcount > 0

    async def use_free_tickets(self, user_id: int, count: int, draw_date: str) -> int:
        """Put up to `count` saved free tickets into this draw. Returns how many
        went in."""
        async with self.db.transaction():
            saved = await self.saved_tickets(user_id)
            if saved < 1:
                raise NoFreeTickets()
            row = await self._one(
                "SELECT free_tickets FROM lottery_tickets "
                "WHERE draw_date = ? AND user_id = ?",
                (draw_date, user_id),
            )
            count = rules.can_use_free(saved, row[0] if row else 0, count)
            if count <= 0:
                raise FreeTicketLimit()
            await self._conn.execute(
                "UPDATE lottery_saved_tickets SET saved = saved - ? WHERE user_id = ?",
                (count, user_id),
            )
            await self._conn.execute(
                "INSERT INTO lottery_tickets (draw_date, user_id, tickets, free_tickets) "
                "VALUES (?, ?, 0, ?) ON CONFLICT(draw_date, user_id) "
                "DO UPDATE SET free_tickets = free_tickets + excluded.free_tickets",
                (draw_date, user_id, count),
            )
        return count

    async def jackpot(self) -> int:
        row = await self._one("SELECT amount FROM lottery_jackpot WHERE id = 1")
        return row[0] if row else rules.JACKPOT_START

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
        self,
        draw_date: str,
        winner_id: int,
        entries: list[Entry],
        jackpot_hit: bool,
        now: datetime,
    ) -> Draw | None:
        """Pay the winner, record the draw and move the jackpot on, once.
        None if this date was already drawn."""
        won_prize = rules.prize(
            sum(e.paid for e in entries), sum(1 for e in entries if e.paid)
        )
        tickets = sum(e.tickets for e in entries)
        async with self.db.transaction():
            jackpot = await self.jackpot()
            won_jackpot = jackpot if jackpot_hit else 0
            cursor = await self._conn.execute(
                "INSERT OR IGNORE INTO lottery_draws (draw_date, winner_id, pot, "
                "tickets, players, drawn_at, jackpot) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    draw_date,
                    winner_id,
                    won_prize,
                    tickets,
                    len(entries),
                    to_db_time(now),
                    won_jackpot,
                ),
            )
            if cursor.rowcount == 0:
                return None
            await self.economy.credit_wallet(winner_id, won_prize + won_jackpot)
            await self._conn.execute(
                "INSERT INTO lottery_jackpot (id, amount) VALUES (1, ?) "
                "ON CONFLICT(id) DO UPDATE SET amount = excluded.amount",
                (rules.next_jackpot(jackpot, jackpot_hit),),
            )
        return Draw(
            draw_date, winner_id, won_prize, tickets, len(entries), now, won_jackpot
        )

    async def last_draw(self) -> Draw | None:
        row = await self._one(
            "SELECT draw_date, winner_id, pot, tickets, players, drawn_at, jackpot "
            "FROM lottery_draws ORDER BY draw_date DESC LIMIT 1"
        )
        if row is None:
            return None
        return Draw(*row[:5], from_db_time(row[5]), row[6])
