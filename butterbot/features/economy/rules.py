"""Economy rules as plain functions: rewards, streaks and amounts.

Nothing here touches Discord or the database, so every rule is unit-tested.
All times are UTC.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta
from enum import Enum

from butterbot.features.economy.errors import (
    InsufficientFunds,
    InvalidAmount,
    NothingAvailable,
    UnreadableAmount,
)

DAILY_BASE = 2_000
DAILY_PER_DAY = 1_000  # added for each day already in the streak
STREAK_BONUS_DAYS = 30  # the bonus stops growing here: 32,000 a day
# Claim every UTC day to keep a streak: missing a whole day breaks it, unless
# the bot was offline. The reminder goes out when this little of the last
# day is left, to streaks at least REMINDER_MIN_STREAK long.
REMINDER_BEFORE = timedelta(hours=6)
REMINDER_MIN_STREAK = 3

# ---- The bank ----
# Interest is paid at midnight UTC, up to the bank's space. Each upgrade
# doubles the space and costs a quarter of the space it adds, so a full bank
# earns an upgrade back in UPGRADE_SHARE / INTEREST_RATE = 50 days, until a
# bank earns INTEREST_CAP a night ($10M at 0.5%): past it, more space only
# keeps more money safe, so rich players' money stops growing on its own.
INTEREST_RATE = 0.005
INTEREST_CAP = 50_000
BANK_START_CAP = 1_000_000
UPGRADE_SHARE = 0.25
MAX_BANK_LEVEL = 30  # $537B of space; keeps every amount inside SQLite's integers

Period = tuple[datetime, datetime]


class StreakStatus(Enum):
    NEW = "new"  # never claimed
    CLAIMABLE = "claimable"  # claim continues the streak
    ALREADY_TODAY = "already_today"
    BROKEN = "broken"  # claim allowed, but the streak starts over


def daily_reward(streak: int) -> tuple[int, int]:
    """(base, bonus) for a claim made with `streak` days already in a row."""
    return DAILY_BASE, DAILY_PER_DAY * min(max(streak, 0), STREAK_BONUS_DAYS)


def overlap(start: datetime, end: datetime, periods: Iterable[Period]) -> timedelta:
    """How much of start..end falls inside the periods (assumed not to overlap)."""
    total = timedelta()
    for p_start, p_end in periods:
        lo, hi = max(start, p_start), min(end, p_end)
        if hi > lo:
            total += hi - lo
    return total


def streak_deadline(last_claim: datetime) -> datetime:
    """The end of the day after the last claim: claim before this to keep the
    streak."""
    return next_reset(last_claim) + timedelta(days=1)


def time_left(
    last_claim: datetime, now: datetime, downtimes: Iterable[Period]
) -> timedelta:
    """Uptime left before the streak breaks; offline time pushes the deadline back."""
    return streak_deadline(last_claim) + overlap(last_claim, now, downtimes) - now


def streak_status(
    last_claim: datetime | None, now: datetime, downtimes: Iterable[Period]
) -> StreakStatus:
    if last_claim is None:
        return StreakStatus.NEW
    if not daily_ready(last_claim, now):
        return StreakStatus.ALREADY_TODAY
    if time_left(last_claim, now, downtimes) <= timedelta():
        return StreakStatus.BROKEN
    return StreakStatus.CLAIMABLE


def next_reset(now: datetime) -> datetime:
    """The next UTC midnight, when a new daily can be claimed."""
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def daily_ready(last_claim: datetime | None, now: datetime) -> bool:
    """True when /daily hasn't been claimed yet this UTC day."""
    return last_claim is None or last_claim.date() != now.date()


def tip(text: str) -> str:
    """One small 💡 line pointing to what to do next."""
    return f"-# 💡 {text}"


EARN_MORE = "Earn more with /mine or /fish"


def balance_tip(daily_is_ready: bool) -> str:
    """Where to find more money, always on your own /balance and /bank."""
    if daily_is_ready:
        return f"/daily is ready • {EARN_MORE}"
    return EARN_MORE


def needs_reminder(
    last_claim: datetime | None,
    now: datetime,
    downtimes: Iterable[Period],
    reminded_on: str | None,
    streak: int = REMINDER_MIN_STREAK,
) -> bool:
    """True once per claim, when the streak ends in less than REMINDER_BEFORE.

    `reminded_on` is the date (YYYY-MM-DD) the last reminder was sent.
    """
    if last_claim is None or streak < REMINDER_MIN_STREAK:
        return False
    if last_claim.date() == now.date():
        return False  # already claimed today
    if reminded_on is not None and reminded_on > last_claim.date().isoformat():
        return False
    return timedelta() < time_left(last_claim, now, downtimes) <= REMINDER_BEFORE


def check_affordable(amount: int | None, available: int) -> int:
    """The amount, if `available` covers it. Same checks and order as before."""
    if available <= 0:
        raise NothingAvailable()
    if amount is None or amount <= 0:
        raise InvalidAmount()
    if amount > available:
        raise InsufficientFunds(available)
    return amount


def interest(bank_balance: int) -> int:
    """A night's interest: INTEREST_RATE of the bank, at most INTEREST_CAP."""
    return min(int(bank_balance * INTEREST_RATE), INTEREST_CAP)


def bank_cap(level: int) -> int:
    """The bank's space at `level`: $1M, doubling each level."""
    level = min(max(level, 1), MAX_BANK_LEVEL)
    return BANK_START_CAP * 2 ** (level - 1)


def bank_upgrade_price(level: int) -> int:
    """What upgrading from `level` costs: a quarter of the space it adds."""
    return int((bank_cap(level + 1) - bank_cap(level)) * UPGRADE_SHARE)


def upgrade_payback_days() -> int:
    """Days of interest on the added space that pay back an upgrade, below the cap."""
    return round(UPGRADE_SHARE / INTEREST_RATE)


def upgrade_payback(level: int) -> int | None:
    """Days a full bank's extra interest takes to pay back upgrading from
    `level`, or None once the interest cap means it earns nothing more."""
    extra = interest(bank_cap(level + 1)) - interest(bank_cap(level))
    if extra <= 0:
        return None
    return -(-bank_upgrade_price(level) // extra)


# ---------------- Typed amounts: "5000", "5k", "2.5m", "50%", "half", "all" ----

SUFFIXES = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}
WORDS = {"all": 100, "max": 100, "allin": 100, "all-in": 100, "half": 50}


def parse_number(text: str) -> int | None:
    """A whole amount like 5000, 5,000, 5k or 2.5m. None if it isn't one."""
    text = text.strip().lower().replace(",", "").replace("_", "").replace(" ", "")
    scale = 1
    if text and text[-1] in SUFFIXES:
        text, scale = text[:-1], SUFFIXES[text[-1]]
    if not text.isascii() or not text.replace(".", "", 1).isdigit():
        return None
    if "." in text and scale == 1:
        return None  # 5.5 coins isn't an amount
    whole, _, frac = text.partition(".")
    # Exact integer maths, so 2.5m is 2,500,000 and not 2,499,999.
    value = int(whole or 0) * scale + int(frac or 0) * scale // 10 ** len(frac)
    return value


def parse_percent(text: str) -> int | None:
    """50% or a word like half/all, as a whole percent 1-100. None otherwise."""
    text = text.strip().lower().replace(" ", "")
    if text in WORDS:
        return WORDS[text]
    if text.endswith("%") and text[:-1].isascii() and text[:-1].isdigit():
        percent = int(text[:-1])
        return percent if 1 <= percent <= 100 else None
    return None


def parse_amount(text: str, available: int) -> int:
    """A typed amount, checked against `available`. Percentages round down."""
    percent = parse_percent(text)
    if percent is not None:
        if available <= 0:
            raise NothingAvailable()
        return check_affordable(max(available * percent // 100, 1), available)
    value = parse_number(text)
    if value is None:
        raise UnreadableAmount(text)
    return check_affordable(value, available)


def give_needs_confirm(amount: int, wallet: int) -> bool:
    """/give asks first when it would send more than half the wallet ("all"
    included), so a slip doesn't hand over everything."""
    return amount * 2 > wallet


IN_BLACKJACK = "You're in a Blackjack game! Finish that first."
