"""Daily claims and reminders through the service, with a controllable clock."""

from datetime import UTC, datetime, timedelta

import pytest

from butterbot.core.uptime import Uptime
from butterbot.features.economy import errors
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.economy.service import EconomyService

DAY = timedelta(days=1)


class Clock:
    def __init__(self):
        self.now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
async def service(db, clock):
    uptime = Uptime(db, clock)
    await uptime.record_startup()
    return EconomyService(EconomyRepository(db), uptime, clock)


async def test_streak_builds_day_by_day(service, clock):
    totals = []
    for _ in range(3):
        totals.append((await service.claim_daily(1)).total)
        clock.now += DAY
    assert totals == [2_000, 3_000, 4_000]


async def test_second_claim_same_day_is_refused(service, clock):
    await service.claim_daily(1)
    clock.now += timedelta(hours=1)
    with pytest.raises(errors.AlreadyClaimed) as refused:
        await service.claim_daily(1)
    assert refused.value.next_reset == datetime(2026, 1, 2, tzinfo=UTC)
    assert await service.wallet(1) == 2_000


async def test_missing_a_day_resets_the_streak(service, clock):
    await service.claim_daily(1)
    clock.now += DAY
    await service.claim_daily(1)
    clock.now += 2 * DAY
    claim = await service.claim_daily(1)
    assert (claim.streak, claim.bonus, claim.streak_reset) == (1, 0, True)


async def test_bot_downtime_keeps_the_streak(db, service, clock):
    await service.claim_daily(1)
    # The bot goes down for 9 days, then restarts.
    clock.now += 9 * DAY
    await service.uptime.record_startup()
    clock.now += timedelta(hours=1)
    claim = await service.claim_daily(1)
    assert (claim.streak, claim.streak_reset) == (2, False)


async def test_first_start_counts_time_since_the_last_claim_as_downtime(db, clock):
    # A claim from months ago, before uptime tracking existed.
    await db._create_user_if_not_exists(1)
    await db.connection.execute(
        "UPDATE users SET daily_streak = 5, last_daily_at = '2025-09-01 08:00:00' "
        "WHERE user_id = 1"
    )
    await db.connection.commit()
    uptime = Uptime(db, clock)
    await uptime.record_startup()
    claim = await EconomyService(EconomyRepository(db), uptime, clock).claim_daily(1)
    assert (claim.streak, claim.bonus) == (6, 5_000)


async def test_reminder_once_late_on_the_last_day(service, clock):
    for _ in range(3):
        await service.claim_daily(1)
        clock.now += DAY
    clock.now -= DAY
    await service.uptime.beat()
    # Last claim was at noon; the streak ends at midnight a day and a half later.
    clock.now += DAY + timedelta(hours=5)
    assert await service.due_reminders() == []
    clock.now += timedelta(hours=2)
    assert await service.due_reminders() == [(1, 3)]
    await service.mark_reminded(1)
    assert await service.due_reminders() == []


async def test_give_checks_the_sender(service):
    with pytest.raises(errors.NothingAvailable):
        await service.give(1, 2, 10)
    await service.set_wallet(1, 100)
    assert await service.give(1, 2, 40) == (60, 40)


async def test_deposit_and_withdraw_by_percent_keep_the_total(service):
    await service.set_wallet(1, 1_000)
    await service.deposit(1, "75%")
    moved = await service.withdraw(1, "all")
    # 750 left the wallet; 7 of it was the deposit fee.
    assert (moved.amount, moved.wallet, moved.bank) == (743, 993, 0)
