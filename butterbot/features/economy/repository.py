"""Database access for wallets, bank accounts and daily claims.

Every method that moves money runs in one transaction, and each UPDATE that
takes money out is guarded in SQL, so concurrent commands can't overdraw or
pay out twice.
"""

from dataclasses import astuple, dataclass
from datetime import datetime, timedelta

from butterbot.core.clock import to_db_time, utcnow
from butterbot.core.database import DatabaseManager
from butterbot.features.economy import ledger, rules
from butterbot.features.economy.errors import (
    AlreadyClaimed,
    BankFull,
    InsufficientFunds,
    TitleOwned,
)
from butterbot.features.economy.ledger import BANK, WALLET, Reason
from butterbot.features.economy.rules import next_reset


@dataclass(frozen=True)
class BankAccount:
    balance: int
    cap: int
    level: int


@dataclass(frozen=True)
class DailyState:
    streak: int
    last_claim: str | None  # as stored, compared exactly when claiming
    reminded_on: str | None
    best: int = 0  # the longest streak ever


@dataclass(frozen=True)
class LedgerEntry:
    at: str
    account: str  # ledger.WALLET or ledger.BANK
    change: int
    balance: int  # the account's balance after
    reason: str
    other_id: int | None
    note: str | None
    count: int  # merged work clicks; 1 otherwise


@dataclass(frozen=True)
class Snapshot:
    day: str
    players: int
    wallets: int
    banks: int
    active: int  # players whose money moved in the last day
    richest_id: int | None
    richest_total: int


@dataclass(frozen=True)
class InterestPaid:
    """A night's interest: how many banks got some, how much, and who most."""

    accounts: int = 0
    total: int = 0
    top_id: int | None = None
    top_amount: int = 0


@dataclass(frozen=True)
class Moved:
    """Result of a deposit or withdrawal."""

    amount: int
    wallet: int
    bank: int


class EconomyRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def _ensure(self, user_id: int) -> None:
        await self.db._create_user_if_not_exists(user_id)

    async def _one(self, sql: str, params: tuple = ()):
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    # ---------------- Wallet ----------------

    async def wallet(self, user_id: int) -> int:
        await self._ensure(user_id)
        return (
            await self._one("SELECT balance FROM users WHERE user_id = ?", (user_id,))
        )[0]

    async def set_wallet(
        self, user_id: int, amount: int, by: int | None = None
    ) -> None:
        """Set a wallet outright (an owner tool). `by`: who set it."""
        await self._ensure(user_id)
        async with self.db.transaction():
            before = (
                await self._one(
                    "SELECT balance FROM users WHERE user_id = ?", (user_id,)
                )
            )[0]
            await self._conn.execute(
                "UPDATE users SET balance = ? WHERE user_id = ?", (amount, user_id)
            )
            await self.record(
                user_id, amount - before, amount, Reason.ADMIN, other_id=by
            )

    async def adjust(
        self, user_id: int, account: str, change: int, by: int, note: str
    ) -> tuple[int, int]:
        """Add (or with a negative change, take) money from a wallet or bank,
        as an owner fix. Refuses to go below zero. Returns (before, after)."""
        await self._ensure(user_id)
        table, column = (
            ("users", "balance")
            if account == WALLET
            else ("user_bank_stats", "bank_balance")
        )
        async with self.db.transaction():
            before = (
                await self._one(
                    f"SELECT {column} FROM {table} WHERE user_id = ?", (user_id,)
                )
            )[0]
            if before + change < 0:
                raise InsufficientFunds(before)
            await self._conn.execute(
                f"UPDATE {table} SET {column} = ? WHERE user_id = ?",
                (before + change, user_id),
            )
            await self.record(
                user_id,
                change,
                before + change,
                Reason.ADMIN,
                account=account,
                other_id=by,
                note=note,
            )
        return before, before + change

    # ---------------- Ledger ----------------

    async def record(
        self,
        user_id: int,
        change: int,
        balance: int,
        reason: Reason,
        *,
        account: str = WALLET,
        other_id: int | None = None,
        note: str | None = None,
        at: datetime | None = None,
    ) -> None:
        """Write why money moved. Call inside the transaction that moved it."""
        if change == 0:
            return
        at = at or utcnow()
        stamp = to_db_time(at)
        if reason in ledger.MERGED:
            cursor = await self._conn.execute(
                "UPDATE money_ledger SET change = change + ?, balance = ?, "
                "count = count + 1, at = ? WHERE id = (SELECT MAX(id) FROM "
                "money_ledger WHERE user_id = ?) AND reason = ? AND account = ? "
                "AND note IS ? AND at >= ?",
                (
                    change,
                    balance,
                    stamp,
                    user_id,
                    reason,
                    account,
                    note,
                    to_db_time(at - ledger.MERGE_WITHIN),
                ),
            )
            if cursor.rowcount:
                return
        await self._conn.execute(
            "INSERT INTO money_ledger (user_id, at, account, change, balance, "
            "reason, other_id, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, stamp, account, change, balance, reason, other_id, note),
        )

    async def history(self, user_id: int, limit: int = 25) -> list[LedgerEntry]:
        """A player's latest money changes, newest first."""
        async with self._conn.execute(
            "SELECT at, account, change, balance, reason, other_id, note, count "
            "FROM money_ledger WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ) as cursor:
            return [LedgerEntry(*row) for row in await cursor.fetchall()]

    async def prune_ledger(self, before: datetime) -> int:
        """Forget ledger rows older than `before`; returns how many."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "DELETE FROM money_ledger WHERE at < ?", (to_db_time(before),)
            )
        return cursor.rowcount

    async def take_snapshot(self, now: datetime) -> Snapshot:
        """Save tonight's totals: how much money there is, and who has most."""
        players, wallets, banks = await self._one(
            "SELECT COUNT(*), COALESCE(SUM(u.balance), 0), "
            "COALESCE(SUM(b.bank_balance), 0) FROM users u "
            "LEFT JOIN user_bank_stats b ON b.user_id = u.user_id"
        )
        richest = await self._one(
            "SELECT u.user_id, u.balance + COALESCE(b.bank_balance, 0) AS total "
            "FROM users u LEFT JOIN user_bank_stats b ON b.user_id = u.user_id "
            "ORDER BY total DESC LIMIT 1"
        )
        active = (
            await self._one(
                "SELECT COUNT(DISTINCT user_id) FROM money_ledger WHERE at >= ?",
                (to_db_time(now - timedelta(days=1)),),
            )
        )[0]
        snap = Snapshot(
            now.date().isoformat(),
            players,
            wallets,
            banks,
            active,
            richest[0] if richest else None,
            richest[1] if richest else 0,
        )
        async with self.db.transaction():
            await self._conn.execute(
                "INSERT OR REPLACE INTO economy_snapshots (day, players, wallets, "
                "banks, active, richest_id, richest_total, taken_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (*astuple(snap), to_db_time(now)),
            )
        return snap

    # ---------------- Moving money ----------------

    async def debit_wallet(
        self,
        user_id: int,
        amount: int,
        reason: Reason,
        *,
        other_id: int | None = None,
        note: str | None = None,
    ) -> int:
        """Take money from a wallet. Call inside an open transaction."""
        row = await self._one(
            "UPDATE users SET balance = balance - ? "
            "WHERE user_id = ? AND balance >= ? RETURNING balance",
            (amount, user_id, amount),
        )
        if row is None:
            available = (
                await self._one(
                    "SELECT balance FROM users WHERE user_id = ?", (user_id,)
                )
            )[0]
            raise InsufficientFunds(available)
        await self.record(
            user_id, -amount, row[0], reason, other_id=other_id, note=note
        )
        return row[0]

    async def credit_wallet(
        self,
        user_id: int,
        amount: int,
        reason: Reason,
        *,
        other_id: int | None = None,
        note: str | None = None,
    ) -> int:
        """Add money to a wallet. Call inside an open transaction."""
        row = await self._one(
            "UPDATE users SET balance = balance + ? WHERE user_id = ? RETURNING balance",
            (amount, user_id),
        )
        await self.record(user_id, amount, row[0], reason, other_id=other_id, note=note)
        return row[0]

    async def transfer(self, from_id: int, to_id: int, amount: int) -> tuple[int, int]:
        """Move money between wallets: both change, or neither does."""
        await self._ensure(from_id)
        await self._ensure(to_id)
        async with self.db.transaction():
            sender = await self.debit_wallet(
                from_id, amount, Reason.GIVE, other_id=to_id
            )
            receiver = await self.credit_wallet(
                to_id, amount, Reason.GIVE, other_id=from_id
            )
        return sender, receiver

    # ---------------- Bank ----------------

    async def bank(self, user_id: int) -> BankAccount:
        await self._ensure(user_id)
        row = await self._one(
            "SELECT bank_balance, bank_cap, bank_level FROM user_bank_stats WHERE user_id = ?",
            (user_id,),
        )
        return BankAccount(*row)

    async def deposit(self, user_id: int, amount: int) -> Moved:
        """Move up to `amount` into the bank, stopping at the bank's cap."""
        await self._ensure(user_id)
        async with self.db.transaction():
            account = await self.bank(user_id)
            moved = min(amount, account.cap - account.balance)
            if moved <= 0:
                raise BankFull(account.balance, account.cap)
            wallet = await self.debit_wallet(user_id, moved, Reason.DEPOSIT)
            bank = (
                await self._one(
                    "UPDATE user_bank_stats SET bank_balance = bank_balance + ? "
                    "WHERE user_id = ? RETURNING bank_balance",
                    (moved, user_id),
                )
            )[0]
            await self.record(user_id, moved, bank, Reason.DEPOSIT, account=BANK)
        return Moved(moved, wallet, bank)

    async def withdraw(self, user_id: int, amount: int) -> Moved:
        await self._ensure(user_id)
        async with self.db.transaction():
            row = await self._one(
                "UPDATE user_bank_stats SET bank_balance = bank_balance - ? "
                "WHERE user_id = ? AND bank_balance >= ? RETURNING bank_balance",
                (amount, user_id, amount),
            )
            if row is None:
                raise InsufficientFunds((await self.bank(user_id)).balance)
            await self.record(user_id, -amount, row[0], Reason.WITHDRAW, account=BANK)
            wallet = await self.credit_wallet(user_id, amount, Reason.WITHDRAW)
        return Moved(amount, wallet, row[0])

    async def resize_banks(self) -> int:
        """Give every bank at least the space its level has now. Never shrinks
        one. Returns how many grew."""
        async with self._conn.execute(
            "SELECT user_id, bank_level, bank_cap FROM user_bank_stats"
        ) as cursor:
            rows = await cursor.fetchall()
        grown = [
            (rules.bank_cap(level), user_id)
            for user_id, level, cap in rows
            if cap is not None and cap < rules.bank_cap(level)
        ]
        if grown:
            async with self.db.transaction():
                await self._conn.executemany(
                    "UPDATE user_bank_stats SET bank_cap = ? WHERE user_id = ?", grown
                )
        return len(grown)

    async def apply_interest(self) -> InterestPaid:
        """Add a day's interest to every bank account, never past its cap."""
        async with self.db.transaction():
            async with self._conn.execute(
                "SELECT user_id, bank_balance, bank_cap FROM user_bank_stats "
                "WHERE bank_balance > 0"
            ) as cursor:
                rows = await cursor.fetchall()
            paid = InterestPaid()
            for user_id, balance, cap in rows:
                new = balance + rules.interest(balance)
                if cap is not None:  # no cap set: no limit
                    new = min(new, cap)
                if new <= balance:
                    continue
                await self._conn.execute(
                    "UPDATE user_bank_stats SET bank_balance = ? WHERE user_id = ?",
                    (new, user_id),
                )
                await self.record(
                    user_id, new - balance, new, Reason.INTEREST, account=BANK
                )
                top = new - balance > paid.top_amount
                paid = InterestPaid(
                    paid.accounts + 1,
                    paid.total + new - balance,
                    user_id if top else paid.top_id,
                    new - balance if top else paid.top_amount,
                )
        return paid

    async def close_day(
        self, now: datetime, forget_before: datetime
    ) -> tuple[InterestPaid, Snapshot] | None:
        """The night's work, once a day: pay interest, forget old ledger rows
        and save the totals, all in one transaction. The saved snapshot marks
        the day as done, so a catch-up after a restart can't pay twice. None
        if today's is done already."""
        async with self.db.transaction():
            if await self._one(
                "SELECT 1 FROM economy_snapshots WHERE day = ?",
                (now.date().isoformat(),),
            ):
                return None
            paid = await self.apply_interest()
            await self.prune_ledger(forget_before)
            return paid, await self.take_snapshot(now)

    # ---------------- Titles ----------------

    async def titles(self, user_id: int) -> tuple[set[str], str | None]:
        """(titles owned, the one shown or None)."""
        async with self._conn.execute(
            "SELECT title_key, shown FROM user_titles WHERE user_id = ?", (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()
        shown = next((key for key, on in rows if on), None)
        return {key for key, _ in rows}, shown

    async def buy_title(self, user_id: int, key: str, price: int) -> int:
        """Pay for a title and show it. Returns the wallet after. Raises
        TitleOwned if they have it already."""
        await self._ensure(user_id)
        async with self.db.transaction():
            owned = await self._one(
                "SELECT 1 FROM user_titles WHERE user_id = ? AND title_key = ?",
                (user_id, key),
            )
            if owned:
                raise TitleOwned()
            wallet = await self.debit_wallet(user_id, price, Reason.TITLE, note=key)
            await self._conn.execute(
                "UPDATE user_titles SET shown = 0 WHERE user_id = ?", (user_id,)
            )
            await self._conn.execute(
                "INSERT INTO user_titles (user_id, title_key, shown, bought_at) "
                "VALUES (?, ?, 1, ?)",
                (user_id, key, to_db_time(utcnow())),
            )
        return wallet

    async def show_title(self, user_id: int, key: str | None) -> None:
        """Show one owned title, or none."""
        async with self.db.transaction():
            await self._conn.execute(
                "UPDATE user_titles SET shown = (title_key IS ?) WHERE user_id = ?",
                (key, user_id),
            )

    # ---------------- Daily ----------------

    async def daily_state(self, user_id: int) -> DailyState:
        await self._ensure(user_id)
        row = await self._one(
            "SELECT daily_streak, last_daily_at, daily_reminder_sent_date, "
            "best_daily_streak FROM users WHERE user_id = ?",
            (user_id,),
        )
        return DailyState(*row)

    async def claim_daily(
        self,
        user_id: int,
        reward: int,
        new_streak: int,
        expected_last_claim: str | None,
        now: datetime,
    ) -> int:
        """Pay the reward and record the claim, unless someone claimed since.

        The claim only applies while last_daily_at still holds the value read
        before it, so a double-click pays once.
        """
        async with self.db.transaction():
            row = await self._one(
                "UPDATE users SET balance = balance + ?, daily_streak = ?, "
                "best_daily_streak = MAX(best_daily_streak, ?), last_daily_at = ? "
                "WHERE user_id = ? AND last_daily_at IS ? RETURNING balance",
                (
                    reward,
                    new_streak,
                    new_streak,
                    to_db_time(now),
                    user_id,
                    expected_last_claim,
                ),
            )
            if row is None:
                raise AlreadyClaimed(next_reset(now))
            await self.record(user_id, reward, row[0], Reason.DAILY, at=now)
        return row[0]

    async def best_streak(self, user_id: int) -> int:
        await self._ensure(user_id)
        return (
            await self._one(
                "SELECT best_daily_streak FROM users WHERE user_id = ?", (user_id,)
            )
        )[0]

    async def record_best_streaks(self) -> int:
        """Count current streaks as best ones where they're higher (the best
        streak was added later). Returns how many changed."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "UPDATE users SET best_daily_streak = daily_streak "
                "WHERE daily_streak > best_daily_streak"
            )
        return cursor.rowcount

    async def streak_holders(self) -> list[tuple[int, DailyState]]:
        async with self._conn.execute(
            "SELECT user_id, daily_streak, last_daily_at, daily_reminder_sent_date, "
            "best_daily_streak FROM users WHERE daily_streak > 0 AND last_daily_at IS NOT NULL"
        ) as cursor:
            rows = await cursor.fetchall()
        return [(row[0], DailyState(*row[1:])) for row in rows]

    async def mark_reminded(self, user_id: int, on: datetime) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "UPDATE users SET daily_reminder_sent_date = ? WHERE user_id = ?",
                (on.date().isoformat(), user_id),
            )
