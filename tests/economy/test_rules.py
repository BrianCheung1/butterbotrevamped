from datetime import UTC, datetime, timedelta

import pytest

from butterbot.features.economy import errors
from butterbot.features.economy import rules as r
from butterbot.features.economy.rules import StreakStatus

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)


def test_daily_reward_grows_by_a_thousand_and_caps_at_30_days():
    assert r.daily_reward(0) == (2_000, 0)
    assert r.daily_reward(1) == (2_000, 1_000)
    assert r.daily_reward(10) == (2_000, 10_000)
    assert r.daily_reward(30) == (2_000, 30_000)
    assert r.daily_reward(500) == (2_000, 30_000)


@pytest.mark.parametrize(
    ("since", "status"),
    [
        (timedelta(hours=1), StreakStatus.ALREADY_TODAY),
        (DAY, StreakStatus.CLAIMABLE),  # the next day
        (DAY + timedelta(hours=11, minutes=59), StreakStatus.CLAIMABLE),
        (DAY + timedelta(hours=12), StreakStatus.BROKEN),  # a whole day missed
        (30 * DAY, StreakStatus.BROKEN),
    ],
)
def test_missing_a_day_breaks_the_streak(since, status):
    # T0 is noon on Jan 1: the streak lasts until midnight at the end of Jan 2.
    assert r.streak_status(T0, T0 + since, []) is status


def test_first_claim_is_new():
    assert r.streak_status(None, T0, []) is StreakStatus.NEW


def test_offline_time_does_not_count():
    # 10 days since the claim, 9 of them with the bot down.
    down = [(T0 + 12 * HOUR, T0 + 9 * DAY + 12 * HOUR)]
    assert r.overlap(T0, T0 + 10 * DAY, down) == 9 * DAY
    assert r.streak_status(T0, T0 + 10 * DAY, down) is StreakStatus.CLAIMABLE
    assert r.streak_status(T0, T0 + 11 * DAY, down) is StreakStatus.BROKEN


def test_downtime_outside_the_gap_is_ignored():
    down = [(T0 - 5 * DAY, T0 - DAY), (T0 + 20 * DAY, T0 + 30 * DAY)]
    assert r.overlap(T0, T0 + 3 * DAY, down) == timedelta(0)


def test_downtime_partly_inside_the_gap_counts_partly():
    down = [(T0 - DAY, T0 + DAY), (T0 + 2 * DAY, T0 + 10 * DAY)]
    assert r.overlap(T0, T0 + 4 * DAY, down) == 3 * DAY  # 1 day + 2 days


def test_reminder_in_the_last_six_hours_once():
    # Claimed Jan 1 at noon; the streak ends at midnight starting Jan 3.
    evening = T0 + DAY + 7 * HOUR  # Jan 2, 19:00: 5 hours left
    assert not r.needs_reminder(T0, T0 + DAY + 5 * HOUR, [], None, 5)  # 7h left
    assert r.needs_reminder(T0, evening, [], None, 5)
    assert not r.needs_reminder(T0, T0 + 2 * DAY, [], None, 5)  # already broken
    # Already reminded since that claim.
    assert not r.needs_reminder(T0, evening, [], evening.date().isoformat(), 5)
    # A reminder from before the claim doesn't count.
    assert r.needs_reminder(T0, evening, [], (T0 - 9 * DAY).date().isoformat(), 5)


def test_no_reminder_for_short_streaks():
    evening = T0 + DAY + 7 * HOUR
    assert not r.needs_reminder(T0, evening, [], None, 2)
    assert r.needs_reminder(T0, evening, [], None, 3)


def test_reminder_waits_out_offline_time():
    down = [(T0 + DAY, T0 + 3 * DAY)]  # two days offline push the deadline back
    assert not r.needs_reminder(T0, T0 + DAY + 7 * HOUR, down, None, 5)
    assert r.needs_reminder(T0, T0 + 3 * DAY + 7 * HOUR, down, None, 5)


def test_next_reset_is_next_utc_midnight():
    assert r.next_reset(T0) == datetime(2026, 1, 2, tzinfo=UTC)


def test_messages_match_the_old_bot():
    assert errors.InsufficientFunds(1500).message == (
        "You don't have enough money for that: you have $1,500."
    )


def test_balance_tip_says_where_money_is():
    assert r.balance_tip(r.LOW_WALLET, 0, True) is None
    assert r.balance_tip(0, 0, False) == "Earn money with /mine or /fish"
    assert (
        r.balance_tip(0, 0, True) == "/daily is ready • Earn more with /mine or /fish"
    )
    assert r.balance_tip(5, 100, False) == (
        "Withdraw from your bank below • Earn more with /mine or /fish"
    )


def test_daily_is_ready_on_a_new_utc_day():
    now = datetime(2026, 5, 2, 0, 1, tzinfo=UTC)
    assert r.daily_ready(None, now)
    assert r.daily_ready(datetime(2026, 5, 1, 23, 59, tzinfo=UTC), now)
    assert not r.daily_ready(datetime(2026, 5, 2, 0, 0, tzinfo=UTC), now)
