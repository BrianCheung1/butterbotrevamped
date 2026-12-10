"""Stealing against a real SQLite database."""

import asyncio
import random
from datetime import UTC, datetime, timedelta

import pytest

from butterbot.features.economy.buffs import Buff
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.steal import config, rules
from butterbot.features.steal.errors import (
    TargetOnCooldown,
    TargetTooPoor,
    ThiefOnCooldown,
    ThiefTooPoor,
)
from butterbot.features.steal.repository import StealRepository

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(days=1)


@pytest.fixture
async def economy(db):
    return EconomyRepository(db)


@pytest.fixture
async def repo(db, economy):
    return StealRepository(db, economy)


async def stats(db, user_id):
    async with db.connection.execute(
        "SELECT * FROM user_steal_stats WHERE user_id = ?", (user_id,)
    ) as cursor:
        return dict(await cursor.fetchone())


class FixedRng(random.Random):
    """random() returns `roll`; everything else is seeded."""

    def __init__(self, roll: float) -> None:
        super().__init__(1)
        self.roll = roll

    def random(self) -> float:
        return self.roll


# ---------------- Rules ----------------


def test_success_rate_grows_with_target_wealth():
    base_poor, _ = rules.success_rate(100_000, {}, {})
    base_rich, _ = rules.success_rate(10_000_000, {}, {})
    assert base_poor == pytest.approx(0.40 + 0.20 * 0.02)
    assert base_rich == pytest.approx(0.60)


def test_buffs_change_the_final_rate_up_to_the_cap():
    far = NOW + timedelta(hours=1)
    lucky = {"steal_success": Buff(1.1, far)}
    guarded = {"steal_resistance": Buff(0.9, far)}
    base, final = rules.success_rate(500_000, lucky, guarded)
    assert final == pytest.approx(base * 1.1 * 0.9)
    _, boosted = rules.success_rate(10_000_000, {"steal_success": Buff(2, far)}, {})
    assert boosted == config.MAX_SUCCESS_RATE


def test_take_is_within_tiers_and_capped():
    rng = random.Random(4)
    for _ in range(200):
        assert 5_000 <= rules.amount_at_stake(100_000, 10_000_000, rng) <= 20_000
        assert rules.amount_at_stake(10**9, 10**9, rng) <= config.MAX_TAKE
        # A thief can only go for what they could pay back if caught.
        assert rules.amount_at_stake(900_000, 150_000, rng) <= 100_000


def test_take_has_no_cliff_at_a_million():
    assert rules.stealable(1_000_000) == 1_000_000
    assert rules.stealable(1_000_001) == pytest.approx(1_000_000.1)
    assert rules.stealable(3_000_000) == pytest.approx(1_200_000)


def test_steal_never_pays_on_average_without_buffs():
    for wallet in (100_000, 500_000, 1_000_000, 5_000_000, 50_000_000):
        _, p = rules.success_rate(wallet, {}, {})
        take = 10_000
        assert p * take - (1 - p) * rules.penalty(take, 10**9) <= 1e-9


def test_penalty_is_capped_by_the_wallet():
    assert rules.penalty(10_000, 1_000_000) == 15_000
    assert rules.penalty(100_000, 120_000) == 120_000


# ---------------- Steals ----------------


async def test_success_moves_money_and_records_both_sides(repo, economy, db):
    await economy.set_wallet(1, 200_000)
    await economy.set_wallet(2, 300_000)
    out = await repo.steal(1, 2, FixedRng(0.0), NOW)
    assert out.success and out.amount > 0
    assert await economy.wallet(1) == 200_000 + out.amount
    assert await economy.wallet(2) == 300_000 - out.amount
    thief, target = await stats(db, 1), await stats(db, 2)
    assert (thief["steals_attempted"], thief["steals_successful"]) == (1, 1)
    assert thief["total_amount_stolen"] == out.amount
    assert target["amount_stolen_by_others"] == out.amount
    assert target["times_stolen_from"] == 1


async def test_failure_pays_the_target(repo, economy, db):
    await economy.set_wallet(1, 200_000)
    await economy.set_wallet(2, 300_000)
    out = await repo.steal(1, 2, FixedRng(0.999), NOW)
    assert not out.success
    assert await economy.wallet(1) == 200_000 - out.amount
    assert await economy.wallet(2) == 300_000 + out.amount
    assert (await stats(db, 1))["amount_lost_to_failed_steals"] == out.amount
    assert (await stats(db, 2))["amount_gained_from_failed_steals"] == out.amount


async def test_thief_cooldown_is_an_hour(repo, economy):
    for user in (1, 2, 3):
        await economy.set_wallet(user, 500_000)
    await repo.steal(1, 2, FixedRng(0.0), NOW)
    with pytest.raises(ThiefOnCooldown):
        await repo.steal(1, 3, FixedRng(0.0), NOW + timedelta(minutes=59))
    await repo.steal(1, 3, FixedRng(0.0), NOW + timedelta(minutes=61))


async def test_target_cooldown_names_the_target(repo, economy):
    for user in (1, 2, 3):
        await economy.set_wallet(user, 500_000)
    await repo.steal(1, 2, FixedRng(0.0), NOW)
    with pytest.raises(TargetOnCooldown) as err:
        await repo.steal(3, 2, FixedRng(0.0), NOW + timedelta(hours=2))
    assert err.value.message.startswith("<@2> was stolen from recently")
    await repo.steal(3, 2, FixedRng(0.0), NOW + timedelta(hours=3, minutes=1))


async def test_two_steals_at_once_only_one_goes_through(repo, economy):
    for user in (1, 2, 3):
        await economy.set_wallet(user, 500_000)
    results = await asyncio.gather(
        repo.steal(1, 2, FixedRng(0.0), NOW),
        repo.steal(1, 3, FixedRng(0.0), NOW),
        return_exceptions=True,
    )
    assert sum(isinstance(r, ThiefOnCooldown) for r in results) == 1
    assert sum(not isinstance(r, Exception) for r in results) == 1


async def test_poor_target_or_thief_is_refused_and_nothing_changes(repo, economy, db):
    await economy.set_wallet(1, 500_000)
    await economy.set_wallet(2, 99_999)
    with pytest.raises(TargetTooPoor):
        await repo.steal(1, 2, FixedRng(0.0), NOW)
    await economy.set_wallet(1, 99_999)
    await economy.set_wallet(2, 500_000)
    with pytest.raises(ThiefTooPoor):
        await repo.steal(1, 2, FixedRng(0.0), NOW)
    assert (await stats(db, 1))["steals_attempted"] == 0
    # A refused steal doesn't start a cooldown.
    await repo.check_cooldowns(1, 2, NOW)


async def test_recently_stolen_from_lists_protected_users(repo, economy):
    for user in (1, 2):
        await economy.set_wallet(user, 500_000)
    await repo.steal(1, 2, FixedRng(0.0), NOW)
    assert await repo.recently_stolen_from(NOW) == [(2, NOW + timedelta(hours=3))]
    assert await repo.recently_stolen_from(LATER) == []
