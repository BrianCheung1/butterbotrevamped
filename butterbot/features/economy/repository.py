"""Database access for wallets, bank accounts and daily claims.

Every method that moves money runs in one transaction, and each UPDATE that
takes money out is guarded in SQL, so concurrent commands can't overdraw or
pay out twice.
"""

from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import to_db_time, utcnow
from butterbot.core.database import DatabaseManager
from butterbot.features.economy import rules
from butterbot.features.economy.errors import (
    AlreadyClaimed,
    BankFull,
    InsufficientFunds,
    TitleOwned,
)
from butterbot.features.economy.rules import INTEREST_RATE, next_reset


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


@dataclass(frozen=True)
class Moved:
    """Result of a deposit or withdrawal."""

    amount: int  # what reached its destination
    wallet: int
    bank: int
    fee: int = 0  # deposits: taken from the wallet on top of `amount`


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

    async def set_wallet(self, user_id: int, amount: int) -> None:
        await self._ensure(user_id)
        async with self.db.transaction():
            await self._conn.execute(
                "UPDATE users SET balance = ? WHERE user_id = ?", (amount, user_id)
            )

    async def debit_wallet(self, user_id: int, amount: int) -> int:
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
        return row[0]

    async def credit_wallet(self, user_id: int, amount: int) -> int:
        """Add money to a wallet. Call inside an open transaction."""
        row = await self._one(
            "UPDATE users SET balance = balance + ? WHERE user_id = ? RETURNING balance",
            (amount, user_id),
        )
        return row[0]

    async def transfer(self, from_id: int, to_id: int, amount: int) -> tuple[int, int]:
        """Move money between wallets: both change, or neither does."""
        await self._ensure(from_id)
        await self._ensure(to_id)
        async with self.db.transaction():
            sender = await self.debit_wallet(from_id, amount)
            receiver = await self.credit_wallet(to_id, amount)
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
        """Take up to `amount` from the wallet into the bank. The deposit fee
        comes out of it, and what lands stops at the bank's space."""
        await self._ensure(user_id)
        async with self.db.transaction():
            account = await self.bank(user_id)
            taken, fee, landed = rules.split_deposit(
                amount, account.cap - account.balance
            )
            if landed <= 0:
                raise BankFull(account.balance, account.cap)
            wallet = await self.debit_wallet(user_id, taken)
            bank = (
                await self._one(
                    "UPDATE user_bank_stats SET bank_balance = bank_balance + ? "
                    "WHERE user_id = ? RETURNING bank_balance",
                    (landed, user_id),
                )
            )[0]
        return Moved(landed, wallet, bank, fee)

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
            wallet = await self.credit_wallet(user_id, amount)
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

    async def apply_interest(self) -> int:
        """Add a day's interest to every bank account, never past its cap.
        Returns how many got some."""
        cap = "COALESCE(bank_cap, 9223372036854775807)"  # no cap set: no limit
        async with self.db.transaction():
            async with self._conn.execute(
                "UPDATE user_bank_stats SET bank_balance = "
                f"MIN({cap}, bank_balance + CAST(bank_balance * ? AS INTEGER)) "
                f"WHERE CAST(bank_balance * ? AS INTEGER) > 0 AND bank_balance < {cap} "
                "RETURNING user_id",
                (INTEREST_RATE, INTEREST_RATE),
            ) as cursor:
                return len(await cursor.fetchall())

    # ---------------- Titles ----------------

    async def titles(self, user_id: int) -> tuple[set[str], str | None]:
        """(titles owned, the one shown or None)."""
        async with self._conn.execute(
            "SELECT title_key, shown FROM user_titles WHERE user_id = ?", (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()
        shown = next((key for key, on in rows if on), None)
        return {key for key, _ in rows}, shown

    async def shown_titles(self) -> dict[int, str]:
        """Every player's shown title, by user id."""
        async with self._conn.execute(
            "SELECT user_id, title_key FROM user_titles WHERE shown = 1"
        ) as cursor:
            return dict(await cursor.fetchall())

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
            wallet = await self.debit_wallet(user_id, price)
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
            "SELECT daily_streak, last_daily_at, daily_reminder_sent_date "
            "FROM users WHERE user_id = ?",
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
                "last_daily_at = ? "
                "WHERE user_id = ? AND last_daily_at IS ? RETURNING balance",
                (reward, new_streak, to_db_time(now), user_id, expected_last_claim),
            )
        if row is None:
            raise AlreadyClaimed(next_reset(now))
        return row[0]

    async def streak_holders(self) -> list[tuple[int, DailyState]]:
        async with self._conn.execute(
            "SELECT user_id, daily_streak, last_daily_at, daily_reminder_sent_date "
            "FROM users WHERE daily_streak > 0 AND last_daily_at IS NOT NULL"
        ) as cursor:
            rows = await cursor.fetchall()
        return [(row[0], DailyState(*row[1:])) for row in rows]

    async def mark_reminded(self, user_id: int, on: datetime) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "UPDATE users SET daily_reminder_sent_date = ? WHERE user_id = ?",
                (on.date().isoformat(), user_id),
            )
