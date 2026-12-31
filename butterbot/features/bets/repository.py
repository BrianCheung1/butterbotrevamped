"""Bets and their stakes. A stake leaves the wallet in the transaction that
saves it, and every payout and refund of a bet goes in the one transaction
that closes it, so a bet is paid once."""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from butterbot.core.clock import from_db_time, to_db_time
from butterbot.core.database import DatabaseManager
from butterbot.features.bets import rules
from butterbot.features.bets.rules import Stake, Status
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.ledger import Reason
from butterbot.features.economy.repository import EconomyRepository


class BetClosed(EconomyError):
    def __init__(self) -> None:
        super().__init__("This bet isn't taking stakes any more.")


class OtherSide(EconomyError):
    def __init__(self, answer: str) -> None:
        super().__init__(
            f"You've already bet on **{answer}**. You can add to that, not switch."
        )


@dataclass(frozen=True)
class Bet:
    id: int
    guild_id: int
    channel_id: int
    message_id: int | None
    created_by: int
    opened_at: datetime
    closes_at: datetime
    status: str
    winner: str | None
    note: str | None
    settled_at: datetime | None
    question: str
    answers: str  # JSON {key: answer}
    reposted: int = 0  # 1 once the card was sent again when betting closed

    def taking(self, now: datetime) -> bool:
        return self.status == Status.OPEN and now < self.closes_at

    @property
    def sides(self) -> dict[str, str]:
        """{key: answer}, in order."""
        return json.loads(self.answers or "{}")

    @property
    def label(self) -> str:
        return self.label_for(self.id)

    @staticmethod
    def label_for(bet_id: int) -> str:
        """The money ledger's note for a bet's stakes and payouts."""
        return f"Bet #{bet_id}"


COLUMNS = (
    "id, guild_id, channel_id, message_id, created_by, "
    "opened_at, closes_at, status, winner, note, settled_at, question, answers, "
    "reposted"
)
TIMES = {5, 6, 10}  # columns written with to_db_time


def _bet(row) -> Bet:
    return Bet(*(from_db_time(v) if i in TIMES else v for i, v in enumerate(row)))


class BetRepository:
    def __init__(self, db: DatabaseManager, economy: EconomyRepository) -> None:
        self.db = db
        self.economy = economy

    @property
    def _conn(self):
        return self.db.connection

    async def _one(self, sql: str, params: tuple = ()):
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def _all(self, sql: str, params: tuple = ()):
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchall()

    async def open(
        self,
        guild_id: int,
        channel_id: int,
        created_by: int,
        opened_at: datetime,
        closes_at: datetime,
        question: str,
        answers: dict[str, str],
    ) -> Bet:
        async with self.db.transaction():
            row = await self._one(
                "INSERT INTO bets (guild_id, channel_id, created_by, "
                "opened_at, closes_at, question, answers) "
                f"VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING {COLUMNS}",
                (guild_id, channel_id, created_by, to_db_time(opened_at),
                 to_db_time(closes_at), question, json.dumps(answers)),
            )  # fmt: skip
        return _bet(row)

    async def set_message(
        self, bet_id: int, channel_id: int, message_id: int, reposted: bool = False
    ) -> None:
        """Where the bet's card is; `reposted`: the card sent again when
        betting closed (so it's sent again only once)."""
        async with self.db.transaction():
            await self._conn.execute(
                "UPDATE bets SET channel_id = ?, message_id = ?, "
                "reposted = MAX(reposted, ?) WHERE id = ?",
                (channel_id, message_id, int(reposted), bet_id),
            )

    async def get(self, bet_id: int) -> Bet | None:
        row = await self._one(f"SELECT {COLUMNS} FROM bets WHERE id = ?", (bet_id,))
        return _bet(row) if row else None

    async def waiting(self) -> list[Bet]:
        """Every bet not settled yet, oldest first."""
        rows = await self._all(
            f"SELECT {COLUMNS} FROM bets WHERE status = ? ORDER BY id", (Status.OPEN,)
        )
        return [_bet(r) for r in rows]

    async def open_in(self, guild_id: int) -> list[Bet]:
        rows = await self._all(
            f"SELECT {COLUMNS} FROM bets WHERE status = ? AND guild_id = ? ORDER BY id",
            (Status.OPEN, guild_id),
        )
        return [_bet(r) for r in rows]

    async def stakes(self, bet_id: int) -> list[Stake]:
        rows = await self._all(
            "SELECT user_id, side, amount, placed_at FROM bet_stakes "
            "WHERE bet_id = ? ORDER BY id",
            (bet_id,),
        )
        return [Stake(u, side, a, from_db_time(at)) for u, side, a, at in rows]

    async def stake_of(self, bet_id: int, user_id: int) -> tuple[str, int] | None:
        """(the answer, how much) one person has on a bet, or None."""
        row = await self._one(
            "SELECT side, SUM(amount) FROM bet_stakes WHERE bet_id = ? AND user_id = ? "
            "GROUP BY side ORDER BY MIN(id) LIMIT 1",
            (bet_id, user_id),
        )
        return (row[0], row[1]) if row else None

    async def place(
        self,
        bet_id: int,
        user_id: int,
        side: str,
        amount: int,
        clock: Callable[[], datetime],
    ) -> int:
        """Take a stake from the wallet; returns the wallet after. Refused
        once the bet stops taking stakes (checked inside the transaction,
        so a stake can't slip in after it closed), or on the other side of
        theirs."""
        await self.economy._ensure(user_id)
        async with self.db.transaction():
            now = clock()
            bet = await self.get(bet_id)
            if bet is None or not bet.taking(now):
                raise BetClosed()
            if side not in bet.sides:
                raise BetClosed()  # an old button for an answer it doesn't have
            row = await self._one(
                "SELECT side FROM bet_stakes WHERE bet_id = ? AND user_id = ? LIMIT 1",
                (bet_id, user_id),
            )
            if row and row[0] != side:
                raise OtherSide(bet.sides.get(row[0], row[0]))
            wallet = await self.economy.debit_wallet(
                user_id, amount, Reason.BET, note=bet.label
            )
            await self._conn.execute(
                "INSERT INTO bet_stakes (bet_id, user_id, side, amount, placed_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (bet_id, user_id, side, amount, to_db_time(now)),
            )
        return wallet

    async def extend(
        self, bet_id: int, was: datetime, closes_at: datetime, now: datetime
    ) -> bool:
        """Move betting's close from `was` to `closes_at`; False once betting
        has stopped, or if its close changed since `was` was read."""
        async with self.db.transaction():
            row = await self._one(
                "UPDATE bets SET closes_at = ? WHERE id = ? AND status = ? "
                "AND closes_at = ? AND closes_at > ? AND reposted = 0 RETURNING id",
                (to_db_time(closes_at), bet_id, Status.OPEN, to_db_time(was),
                 to_db_time(now)),
            )  # fmt: skip
        return row is not None

    async def close_betting(self, bet_id: int, now: datetime) -> bool:
        """Stop taking stakes now; False when it had already stopped."""
        async with self.db.transaction():
            row = await self._one(
                "UPDATE bets SET closes_at = ? "
                "WHERE id = ? AND status = ? AND closes_at > ? RETURNING id",
                (to_db_time(now), bet_id, Status.OPEN, to_db_time(now)),
            )
        return row is not None

    async def close(
        self,
        bet_id: int,
        winner: str | None,
        clock: Callable[[], datetime],
        note: str | None = None,
        why: str | None = None,
        once_closed: bool = False,
    ) -> tuple[Bet, rules.Result] | None:
        """Pay a bet out to `winner`'s stakes (or give every stake back, with
        no winner) once, in one transaction with reading its stakes, so a
        stake placed a moment earlier is in it. None when it can't: already
        closed (another click, the job), not a known answer, or still taking
        stakes with `once_closed`. `why` replaces the reason it was given back."""
        async with self.db.transaction():
            now = clock()
            bet = await self.get(bet_id)
            if bet is None or bet.status != Status.OPEN:
                return None
            if once_closed and bet.taking(now):
                return None
            if winner is not None and winner not in bet.sides:
                return None
            result = rules.pool(await self.stakes(bet_id), winner)
            if why:
                result = replace(result, why=why)
            if not result.payouts and result.why:  # given back: the reason first
                note = f"{result.why} • {note}" if note else result.why
            status = Status.SETTLED if result.payouts else Status.REFUNDED
            await self._conn.execute(
                "UPDATE bets SET status = ?, winner = ?, note = ?, settled_at = ? "
                "WHERE id = ?",
                (status, result.winner, note, to_db_time(now), bet_id),
            )
            for user, amount in result.payouts.items():
                await self.economy.credit_wallet(
                    user, amount, Reason.PAYOUT, note=bet.label
                )
            for user, amount in result.refunds.items():
                await self.economy.credit_wallet(
                    user, amount, Reason.REFUND, note=bet.label
                )
        return await self.get(bet_id), result
