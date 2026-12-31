"""Lottery tickets, draws and the jackpot. Paying for tickets and paying the
winner each happen in one transaction with the record of it."""

from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import from_db_time, to_db_time
from butterbot.core.database import DatabaseManager
from butterbot.core.embeds import next_midnight, when
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.ledger import Reason
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.lottery import rules


class TicketLimit(EconomyError):
    def __init__(self) -> None:
        super().__init__(
            f"You've bought the most tickets allowed ({rules.MAX_TICKETS}) for "
            f"today's draw. Try again {when(next_midnight())}."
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
    jackpot: int  # the jackpot at the draw
    winners: tuple[tuple[int, int], ...]  # (user_id, amount won); empty if none
    tickets: int
    players: int
    drawn_at: datetime


@dataclass(frozen=True)
class Activity:
    user_id: int
    paid: int  # tickets bought
    free: int  # free tickets used
    at: datetime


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

    async def _log(
        self, draw_date: str, user_id: int, paid: int, free: int, at: datetime
    ) -> None:
        await self._conn.execute(
            "INSERT INTO lottery_activity (draw_date, user_id, paid, free, at) "
            "VALUES (?, ?, ?, ?, ?)",
            (draw_date, user_id, paid, free, to_db_time(at)),
        )

    async def prune_activity(self, before: str) -> int:
        """Drop the activity of draws before `before` (a draw date); returns
        how many rows. Only the current draw's panel shows it."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "DELETE FROM lottery_activity WHERE draw_date < ?", (before,)
            )
        return cursor.rowcount

    async def activity(self, draw_date: str, limit: int = 5) -> list[Activity]:
        """The latest purchases and free tickets used for this draw, newest first."""
        async with self._conn.execute(
            "SELECT user_id, paid, free, at FROM lottery_activity "
            "WHERE draw_date = ? ORDER BY id DESC LIMIT ?",
            (draw_date, limit),
        ) as cursor:
            rows = await cursor.fetchall()
        return [Activity(u, p, f, from_db_time(at)) for u, p, f, at in rows]

    async def buy(
        self, user_id: int, count: int, draw_date: str, now: datetime
    ) -> tuple[int, int]:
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
                user_id,
                count * rules.TICKET_PRICE,
                Reason.LOTTERY_TICKETS,
                note=str(count),
            )
            await self._add_to_jackpot(rules.jackpot_cut(count))
            await self._log(draw_date, user_id, count, 0, now)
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

    async def use_free_tickets(
        self, user_id: int, count: int, draw_date: str, now: datetime
    ) -> int:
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
            await self._log(draw_date, user_id, 0, count, now)
        return count

    async def raise_to_start(self) -> None:
        """Lift a jackpot below JACKPOT_START up to it (after the start was raised)."""
        async with self.db.transaction():
            await self._conn.execute(
                "UPDATE lottery_jackpot SET amount = ? WHERE id = 1 AND amount < ?",
                (rules.JACKPOT_START, rules.JACKPOT_START),
            )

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

    async def _add_to_jackpot(self, amount: int) -> None:
        await self._conn.execute(
            "INSERT INTO lottery_jackpot (id, amount) VALUES (1, ?) "
            "ON CONFLICT(id) DO UPDATE SET amount = amount + ?",
            (rules.JACKPOT_START + amount, amount),
        )

    async def settle(
        self,
        draw_date: str,
        entries: list[Entry],
        hits: dict[int, int],
        now: datetime,
    ) -> Draw | None:
        """Record the draw, pay anyone who hit and reset the jackpot if it was
        won, once. None if this date was already drawn."""
        tickets = sum(e.tickets for e in entries)
        async with self.db.transaction():
            jackpot = await self.jackpot()
            shares = rules.split(jackpot, hits)
            top = max(shares, key=shares.get) if shares else 0
            # pot holds the jackpot at the draw; jackpot what was paid out.
            cursor = await self._conn.execute(
                "INSERT OR IGNORE INTO lottery_draws (draw_date, winner_id, pot, "
                "tickets, players, drawn_at, jackpot) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    draw_date,
                    top,
                    jackpot,
                    tickets,
                    len(entries),
                    to_db_time(now),
                    sum(shares.values()),
                ),
            )
            if cursor.rowcount == 0:
                return None
            for user_id, amount in shares.items():
                await self.economy.credit_wallet(user_id, amount, Reason.LOTTERY_WIN)
                await self._conn.execute(
                    "INSERT INTO lottery_winners (draw_date, user_id, amount) "
                    "VALUES (?, ?, ?)",
                    (draw_date, user_id, amount),
                )
            if shares:
                await self._conn.execute(
                    "INSERT INTO lottery_jackpot (id, amount) VALUES (1, ?) "
                    "ON CONFLICT(id) DO UPDATE SET amount = excluded.amount",
                    (rules.JACKPOT_START,),
                )
        winners = tuple(sorted(shares.items(), key=lambda w: -w[1]))
        return Draw(draw_date, jackpot, winners, tickets, len(entries), now)

    async def jackpot_winners(self, limit: int = 3) -> list[tuple[str, int, int]]:
        """The latest jackpot wins, newest first: (draw_date, user_id, amount)."""
        async with self._conn.execute(
            "SELECT draw_date, user_id, amount FROM lottery_winners "
            "ORDER BY draw_date DESC, amount DESC LIMIT ?",
            (limit,),
        ) as cursor:
            return [tuple(r) for r in await cursor.fetchall()]

    async def last_draw(self) -> Draw | None:
        row = await self._one(
            "SELECT draw_date, winner_id, pot, tickets, players, drawn_at, jackpot "
            "FROM lottery_draws ORDER BY draw_date DESC LIMIT 1"
        )
        if row is None:
            return None
        date, winner_id, pot, tickets, players, drawn_at, paid = row
        async with self._conn.execute(
            "SELECT user_id, amount FROM lottery_winners WHERE draw_date = ? "
            "ORDER BY amount DESC",
            (date,),
        ) as cursor:
            winners = tuple(tuple(r) for r in await cursor.fetchall())
        if not winners and winner_id and paid:  # a draw from the old pot lottery
            winners = ((winner_id, pot + paid),)
        return Draw(date, pot, winners, tickets, players, from_db_time(drawn_at))
