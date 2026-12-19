"""Economy actions: applies the rules and records the results.

The cog calls these and turns the results into Discord messages. Errors from
butterbot.features.economy.errors say why an action was refused.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import from_db_time, utcnow
from butterbot.core.uptime import Uptime
from butterbot.features.economy import ledger, rules
from butterbot.features.economy.errors import AlreadyClaimed
from butterbot.features.economy.repository import (
    BankAccount,
    EconomyRepository,
    InterestPaid,
    Moved,
    Snapshot,
)
from butterbot.features.economy.rules import StreakStatus


@dataclass(frozen=True)
class DailyClaim:
    base: int
    bonus: int
    streak: int
    balance: int
    streak_reset: bool
    next_claim_at: datetime
    best: int = 0  # the longest streak ever, this claim included

    @property
    def total(self) -> int:
        return self.base + self.bonus


@dataclass(frozen=True)
class Profile:
    wallet: int
    bank: BankAccount
    streak: int
    title: str | None = None  # the title key shown, if any
    best: int = 0  # the longest daily streak ever

    @property
    def net_worth(self) -> int:
        return self.wallet + self.bank.balance


class EconomyService:
    def __init__(
        self,
        repository: EconomyRepository,
        uptime: Uptime,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.repo = repository
        self.uptime = uptime
        self.clock = clock

    async def wallet(self, user_id: int) -> int:
        return await self.repo.wallet(user_id)

    async def set_wallet(
        self, user_id: int, amount: int, by: int | None = None
    ) -> None:
        await self.repo.set_wallet(user_id, amount, by)

    async def bank(self, user_id: int) -> BankAccount:
        return await self.repo.bank(user_id)

    async def profile(self, user_id: int) -> Profile:
        state = await self.repo.daily_state(user_id)
        _, shown = await self.repo.titles(user_id)
        return Profile(
            await self.repo.wallet(user_id),
            await self.repo.bank(user_id),
            state.streak,
            shown,
            state.best,
        )

    async def give(self, from_id: int, to_id: int, amount: int) -> tuple[int, int]:
        rules.check_affordable(amount, await self.repo.wallet(from_id))
        return await self.repo.transfer(from_id, to_id, amount)

    async def deposit(self, user_id: int, text: str) -> Moved:
        """Deposit a typed amount (5k, 50%, all) of the wallet, up to the cap."""
        wallet = await self.repo.wallet(user_id)
        return await self.repo.deposit(user_id, rules.parse_amount(text, wallet))

    async def withdraw(self, user_id: int, text: str) -> Moved:
        """Withdraw a typed amount (5k, 50%, all) of the bank balance."""
        bank = await self.repo.bank(user_id)
        return await self.repo.withdraw(user_id, rules.parse_amount(text, bank.balance))

    async def claim_daily(self, user_id: int) -> DailyClaim:
        now = self.clock()
        state = await self.repo.daily_state(user_id)
        last = from_db_time(state.last_claim)
        downtimes = await self.uptime.downtimes_since(last) if last else []
        status = rules.streak_status(last, now, downtimes)
        if status is StreakStatus.ALREADY_TODAY:
            raise AlreadyClaimed(rules.next_reset(now))

        streak = 0 if status is StreakStatus.BROKEN else state.streak
        base, bonus = rules.daily_reward(streak)
        balance = await self.repo.claim_daily(
            user_id, base + bonus, streak + 1, state.last_claim, now
        )
        return DailyClaim(
            base,
            bonus,
            streak + 1,
            balance,
            status is StreakStatus.BROKEN,
            rules.next_reset(now),
            max(state.best, streak + 1),
        )

    async def due_reminders(self) -> list[tuple[int, int]]:
        """(user_id, streak) for everyone whose streak breaks in a few hours."""
        now = self.clock()
        holders = await self.repo.streak_holders()
        if not holders:
            return []
        oldest = min(from_db_time(state.last_claim) for _, state in holders)
        downtimes = await self.uptime.downtimes_since(oldest)
        return [
            (user_id, state.streak)
            for user_id, state in holders
            if rules.needs_reminder(
                from_db_time(state.last_claim),
                now,
                downtimes,
                state.reminded_on,
                state.streak,
            )
        ]

    async def mark_reminded(self, user_id: int) -> None:
        await self.repo.mark_reminded(user_id, self.clock())

    async def resize_banks(self) -> int:
        return await self.repo.resize_banks()

    async def close_the_day(self) -> tuple[InterestPaid, Snapshot] | None:
        """Pay the night's bank interest, save its economy totals and forget
        ledger rows older than ledger.KEEP_FOR, once a day. None if today's
        was done already (a restart's catch-up after the midnight run)."""
        now = self.clock()
        return await self.repo.close_day(now, now - ledger.KEEP_FOR)

    async def record_best_streaks(self) -> int:
        return await self.repo.record_best_streaks()
