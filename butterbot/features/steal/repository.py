"""A whole steal in one transaction: cooldowns, balances, money and stats.

Checking the cooldowns inside the transaction means two steals at once can't
both get through, and the money and stats always change together.
"""

import random
from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import to_db_time, utcnow
from butterbot.core.database import DatabaseManager
from butterbot.features.economy import buffs
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.steal import rules
from butterbot.features.steal.config import MIN_BALANCE_TO_STEAL
from butterbot.features.steal.errors import (
    TargetOnCooldown,
    TargetTooPoor,
    ThiefOnCooldown,
    ThiefTooPoor,
)


@dataclass(frozen=True)
class StealOutcome:
    success: bool
    amount: int
    thief_balance: int  # before the steal
    target_balance: int  # before the steal
    base_rate: float
    final_rate: float
    next_steal_at: datetime | None = None  # when the thief can try again
    protected_until: datetime | None = None  # when the target can be robbed again

    @property
    def thief_after(self) -> int:
        change = self.amount if self.success else -self.amount
        return self.thief_balance + change

    @property
    def target_after(self) -> int:
        change = -self.amount if self.success else self.amount
        return self.target_balance + change


class StealRepository:
    def __init__(self, db: DatabaseManager, economy: EconomyRepository) -> None:
        self.db = db
        self.economy = economy

    @property
    def _conn(self):
        return self.db.connection

    async def _one(self, sql: str, params: tuple = ()):
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def _times(self, user_id: int) -> tuple[datetime | None, datetime | None]:
        """(last stolen from, last tried stealing)."""
        row = await self._one(
            "SELECT last_stolen_from_at, last_stole_from_other_at "
            "FROM user_steal_stats WHERE user_id = ?",
            (user_id,),
        )
        if row is None:
            return None, None
        return _read(row[0]), _read(row[1])

    async def check_cooldowns(
        self, thief_id: int, target_id: int, now: datetime | None = None
    ) -> None:
        """Raise if the target or the thief is on cooldown. Only reads."""
        now = now or utcnow()
        target_ready = rules.target_ready_at((await self._times(target_id))[0])
        if target_ready and now < target_ready:
            raise TargetOnCooldown(target_id, target_ready)
        thief_ready = rules.thief_ready_at((await self._times(thief_id))[1])
        if thief_ready and now < thief_ready:
            raise ThiefOnCooldown(thief_ready)

    async def check_balances(self, thief_id: int, target_id: int) -> None:
        """Raise if either wallet is too small to steal. Only reads."""
        target_balance = await self.economy.wallet(target_id)
        if target_balance < MIN_BALANCE_TO_STEAL:
            raise TargetTooPoor(target_id, target_balance)
        if await self.economy.wallet(thief_id) < MIN_BALANCE_TO_STEAL:
            raise ThiefTooPoor()

    async def steal(
        self,
        thief_id: int,
        target_id: int,
        rng: random.Random,
        now: datetime | None = None,
    ) -> StealOutcome:
        now = now or utcnow()
        stamp = to_db_time(now)
        for user_id in (thief_id, target_id):
            await self.db._create_user_if_not_exists(user_id)
        async with self.db.transaction():
            for user_id in (thief_id, target_id):
                # Users from before steal stats existed may have no row yet.
                await self._conn.execute(
                    "INSERT OR IGNORE INTO user_steal_stats (user_id) VALUES (?)",
                    (user_id,),
                )
            await self.check_cooldowns(thief_id, target_id, now)
            target_balance = await self.economy.wallet(target_id)
            thief_balance = await self.economy.wallet(thief_id)
            if target_balance < MIN_BALANCE_TO_STEAL:
                raise TargetTooPoor(target_id, target_balance)
            if thief_balance < MIN_BALANCE_TO_STEAL:
                raise ThiefTooPoor()

            base, final = rules.success_rate(
                target_balance,
                await buffs.active_buffs(self._conn, thief_id, now),
                await buffs.active_buffs(self._conn, target_id, now),
            )
            take = rules.amount_at_stake(target_balance, thief_balance, rng)
            success = rng.random() < final
            if success:
                amount = take
                await self.economy.debit_wallet(target_id, amount)
                await self.economy.credit_wallet(thief_id, amount)
                await self._conn.execute(
                    "UPDATE user_steal_stats SET steals_attempted = steals_attempted + 1, "
                    "steals_successful = steals_successful + 1, "
                    "total_amount_stolen = total_amount_stolen + ?, "
                    "last_stole_from_other_at = ? WHERE user_id = ?",
                    (amount, stamp, thief_id),
                )
                await self._conn.execute(
                    "UPDATE user_steal_stats SET "
                    "amount_stolen_by_others = amount_stolen_by_others + ?, "
                    "times_stolen_from = times_stolen_from + 1, "
                    "last_stolen_from_at = ? WHERE user_id = ?",
                    (amount, stamp, target_id),
                )
            else:
                amount = rules.penalty(take, thief_balance)
                await self.economy.debit_wallet(thief_id, amount)
                await self.economy.credit_wallet(target_id, amount)
                await self._conn.execute(
                    "UPDATE user_steal_stats SET steals_attempted = steals_attempted + 1, "
                    "steals_failed = steals_failed + 1, "
                    "amount_lost_to_failed_steals = amount_lost_to_failed_steals + ?, "
                    "last_stole_from_other_at = ? WHERE user_id = ?",
                    (amount, stamp, thief_id),
                )
                await self._conn.execute(
                    "UPDATE user_steal_stats SET "
                    "amount_gained_from_failed_steals = amount_gained_from_failed_steals + ?, "
                    "times_stolen_from = times_stolen_from + 1, "
                    "last_stolen_from_at = ? WHERE user_id = ?",
                    (amount, stamp, target_id),
                )
        return StealOutcome(
            success,
            amount,
            thief_balance,
            target_balance,
            base,
            final,
            rules.thief_ready_at(now),
            rules.target_ready_at(now),
        )

    async def recently_stolen_from(
        self, now: datetime | None = None
    ) -> list[tuple[int, datetime]]:
        """(user, when they can be stolen from again) for everyone still protected."""
        now = now or utcnow()
        async with self._conn.execute(
            "SELECT user_id, last_stolen_from_at FROM user_steal_stats "
            "WHERE last_stolen_from_at IS NOT NULL ORDER BY last_stolen_from_at ASC"
        ) as cursor:
            rows = await cursor.fetchall()
        result = []
        for user_id, stamp in rows:
            ready = rules.target_ready_at(_read(stamp))
            if ready and ready > now:
                result.append((user_id, ready))
        return result


def _read(text: str | None) -> datetime | None:
    return buffs.parse_time(text) if text else None


@dataclass(frozen=True)
class Target:
    """Someone the thief could rob right now, with the odds and stakes."""

    user_id: int
    wallet: int
    chance: float
    usual: tuple[int, int]  # what most steals go for
    most: int  # the most this steal could go for

    @property
    def risk(self) -> int:
        """The most getting caught could cost."""
        return rules.penalty(self.most, 10**18)


async def targets(
    repo: "StealRepository",
    thief_id: int,
    member_ids: set[int],
    now: datetime | None = None,
) -> list[Target]:
    """Members with enough in their wallet who aren't protected, richest first."""
    now = now or utcnow()
    protected = {user_id for user_id, _ in await repo.recently_stolen_from(now)}
    thief_wallet = await repo.economy.wallet(thief_id)
    thief_buffs = await buffs.active_buffs(repo._conn, thief_id, now)
    async with repo._conn.execute(
        "SELECT user_id, balance FROM users WHERE balance >= ? ORDER BY balance DESC",
        (MIN_BALANCE_TO_STEAL,),
    ) as cursor:
        rows = await cursor.fetchall()
    found = []
    for user_id, wallet in rows:
        if user_id == thief_id or user_id not in member_ids or user_id in protected:
            continue
        _, chance = rules.success_rate(
            wallet, thief_buffs, await buffs.active_buffs(repo._conn, user_id, now)
        )
        low, high, most = rules.take_range(wallet, thief_wallet)
        found.append(Target(user_id, wallet, chance, (low, high), most))
    return found


async def thief_ready_at(
    repo: "StealRepository", thief_id: int, now: datetime | None = None
) -> datetime | None:
    """When the thief can try again, or None if they can now."""
    now = now or utcnow()
    ready = rules.thief_ready_at((await repo._times(thief_id))[1])
    return ready if ready and ready > now else None
