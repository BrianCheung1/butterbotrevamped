from datetime import UTC, datetime, timedelta

import pytest

from butterbot.features.economy import errors
from butterbot.features.economy import rules as r
from butterbot.features.economy.rules import StreakStatus

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
DAY = timedelta(days=1)


def test_daily_reward_doubles_and_caps():
    assert r.daily_reward(0) == (1_000, 0)
    assert r.daily_reward(1) == (1_000, 1_000)
    assert r.daily_reward(3) == (1_000, 4_000)
    assert r.daily_reward(10) == (1_000, 512_000)
    assert r.daily_reward(11) == (1_000, 1_000_000)
    assert r.daily_reward(500) == (1_000, 1_000_000)


@pytest.mark.parametrize(
    ("since", "status"),
    [
        (timedelta(hours=1), StreakStatus.ALREADY_TODAY),
        (DAY, StreakStatus.CLAIMABLE),
        (6 * DAY + timedelta(hours=23), StreakStatus.CLAIMABLE),
        (7 * DAY, StreakStatus.BROKEN),
        (30 * DAY, StreakStatus.BROKEN),
    ],
)
def test_streak_breaks_after_a_week(since, status):
    assert r.streak_status(T0, T0 + since, []) is status


def test_first_claim_is_new():
    assert r.streak_status(None, T0, []) is StreakStatus.NEW


def test_offline_time_does_not_count():
    # 10 days since the claim, 5 of them with the bot down: 5 days count.
    down = [(T0 + 2 * DAY, T0 + 7 * DAY)]
    assert r.effective_elapsed(T0, T0 + 10 * DAY, down) == 5 * DAY
    assert r.streak_status(T0, T0 + 10 * DAY, down) is StreakStatus.CLAIMABLE


def test_downtime_outside_the_gap_is_ignored():
    down = [(T0 - 5 * DAY, T0 - DAY), (T0 + 20 * DAY, T0 + 30 * DAY)]
    assert r.effective_elapsed(T0, T0 + 3 * DAY, down) == 3 * DAY


def test_downtime_partly_inside_the_gap_counts_partly():
    down = [(T0 - DAY, T0 + DAY), (T0 + 2 * DAY, T0 + 10 * DAY)]
    assert r.effective_elapsed(T0, T0 + 4 * DAY, down) == DAY


def test_reminder_once_when_a_day_is_left():
    assert not r.needs_reminder(T0, T0 + 5 * DAY, [], None)
    assert r.needs_reminder(T0, T0 + 6 * DAY, [], None)
    assert not r.needs_reminder(T0, T0 + 7 * DAY, [], None)  # already broken
    # Already reminded since that claim.
    assert not r.needs_reminder(T0, T0 + 6 * DAY, [], (T0 + 6 * DAY).date().isoformat())
    # A reminder from before the claim doesn't count.
    assert r.needs_reminder(T0, T0 + 6 * DAY, [], (T0 - 9 * DAY).date().isoformat())


def test_reminder_waits_out_offline_time():
    down = [(T0 + DAY, T0 + 3 * DAY)]
    assert not r.needs_reminder(T0, T0 + 7 * DAY, down, None)  # 5 days count
    assert r.needs_reminder(T0, T0 + 8 * DAY, down, None)


def test_next_reset_is_next_utc_midnight():
    assert r.next_reset(T0) == datetime(2026, 1, 2, tzinfo=UTC)


@pytest.mark.parametrize(
    ("percent", "expected"), [("100%", 1001), ("75%", 750), ("50%", 500), ("25%", 250)]
)
def test_percentages_round_down(percent, expected):
    assert r.resolve_amount(None, percent, 1001) == expected


@pytest.mark.parametrize(
    ("amount", "percent", "available", "error"),
    [
        (None, None, 100, errors.NoAmount),
        (10, "50%", 100, errors.AmountAndPercent),
        (10, None, 0, errors.NothingAvailable),
        (None, "25%", 0, errors.NothingAvailable),
        (None, "25%", 3, errors.InvalidAmount),  # 25% of 3 is 0
        (101, None, 100, errors.InsufficientFunds),
    ],
)
def test_resolve_amount_refusals(amount, percent, available, error):
    with pytest.raises(error):
        r.resolve_amount(amount, percent, available)


def test_messages_match_the_old_bot():
    assert errors.InsufficientFunds(1500).message == (
        "You don't have enough balance for this action. Current balance is $1,500."
    )
