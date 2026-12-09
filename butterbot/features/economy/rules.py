"""Economy rules as plain functions: rewards, streaks and amounts.

Nothing here touches Discord or the database, so every rule is unit-tested.
All times are UTC.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta
from enum import Enum

from butterbot.features.economy.errors import (
    AmountAndPercent,
    InsufficientFunds,
    InvalidAmount,
    NoAmount,
    NothingAvailable,
)

DAILY_BASE = 1_000
DAILY_BONUS_CAP = 1_000_000
# A streak breaks once this much bot uptime passes without a claim.
STREAK_WINDOW = timedelta(days=7)
# The reminder goes out when about a day of the window is left.
REMINDER_AFTER = timedelta(days=6)

INTEREST_RATE = 0.001

PERCENTS = ("100%", "75%", "50%", "25%")

Period = tuple[datetime, datetime]


class StreakStatus(Enum):
    NEW = "new"  # never claimed
    CLAIMABLE = "claimable"  # claim continues the streak
    ALREADY_TODAY = "already_today"
    BROKEN = "broken"  # claim allowed, but the streak starts over


def daily_reward(streak: int) -> tuple[int, int]:
    """(base, bonus) for a claim made with `streak` days already in a row."""
    bonus = 0 if streak <= 0 else DAILY_BASE * 2 ** (streak - 1)
    return DAILY_BASE, min(bonus, DAILY_BONUS_CAP)


def overlap(start: datetime, end: datetime, periods: Iterable[Period]) -> timedelta:
    """How much of start..end falls inside the periods (assumed not to overlap)."""
    total = timedelta()
    for p_start, p_end in periods:
        lo, hi = max(start, p_start), min(end, p_end)
        if hi > lo:
            total += hi - lo
    return total


def effective_elapsed(
    last_claim: datetime, now: datetime, downtimes: Iterable[Period]
) -> timedelta:
    """Time since the last claim, leaving out time the bot was offline."""
    return (now - last_claim) - overlap(last_claim, now, downtimes)


def streak_status(
    last_claim: datetime | None, now: datetime, downtimes: Iterable[Period]
) -> StreakStatus:
    if last_claim is None:
        return StreakStatus.NEW
    if last_claim.date() == now.date():
        return StreakStatus.ALREADY_TODAY
    if effective_elapsed(last_claim, now, downtimes) >= STREAK_WINDOW:
        return StreakStatus.BROKEN
    return StreakStatus.CLAIMABLE


def next_reset(now: datetime) -> datetime:
    """The next UTC midnight, when a new daily can be claimed."""
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def needs_reminder(
    last_claim: datetime | None,
    now: datetime,
    downtimes: Iterable[Period],
    reminded_on: str | None,
) -> bool:
    """True once per gap, when about a day is left before the streak breaks.

    `reminded_on` is the date (YYYY-MM-DD) the last reminder was sent.
    """
    if last_claim is None:
        return False
    if reminded_on is not None and reminded_on >= last_claim.date().isoformat():
        return False
    left = effective_elapsed(last_claim, now, downtimes)
    return REMINDER_AFTER <= left < STREAK_WINDOW


def check_affordable(amount: int | None, available: int) -> int:
    """The amount, if `available` covers it. Same checks and order as before."""
    if available <= 0:
        raise NothingAvailable()
    if amount is None or amount <= 0:
        raise InvalidAmount()
    if amount > available:
        raise InsufficientFunds(available)
    return amount


def resolve_amount(
    amount: int | None,
    percent: str | None,
    available: int,
    option: str = "deposit/withdrawal",
) -> int:
    """An amount given directly, or as a percentage of what's available.

    `option` names the choice in the "no amount" message, e.g. "roll".
    """
    if amount is None and percent is None:
        raise NoAmount(option)
    if amount is not None and percent is not None:
        raise AmountAndPercent()
    if percent is not None:
        if percent not in PERCENTS:
            raise InvalidAmount()
        amount = available * int(percent.rstrip("%")) // 100
    return check_affordable(amount, available)


def interest(bank_balance: int) -> int:
    return int(bank_balance * INTEREST_RATE)
