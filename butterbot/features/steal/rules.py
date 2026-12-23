"""Steal odds and amounts, with no Discord or database code. Randomness is passed in."""

import random
from datetime import datetime, timedelta
from enum import Enum

# ---------------- Tuning ----------------

STEAL_COOLDOWN = timedelta(hours=1)
STOLEN_FROM_COOLDOWN = timedelta(hours=3)
MIN_BALANCE_TO_STEAL = 100_000

# Success: 40% against a 100k wallet, rising to 60% at 5M or more.
BASE_SUCCESS_RATE = 0.40
WEALTH_BONUS = 0.20
WEALTH_FOR_FULL_BONUS = 5_000_000

# The take is a share of the target's wallet. Above TAPER_FROM, only
# TAPER_RATE of each extra coin counts, so there's no cliff, and MAX_TAKE caps it.
TAPER_FROM = 1_000_000
TAPER_RATE = 0.1
MAX_TAKE = 250_000

# Getting caught costs the thief this much times what they tried to take, paid
# to the target. With success at most 60%, a steal never pays on average:
# 0.6 * take - 0.4 * 1.5 * take = 0.
FAIL_PENALTY = 1.5


class TheftTier(Enum):
    COMMON = (0.05, 0.075, 85)
    UNCOMMON = (0.075, 0.10, 10)
    RARE = (0.10, 0.15, 4)
    SUPER_RARE = (0.15, 0.20, 1)


THEFT_TIERS = [
    (TheftTier.COMMON.value[0], TheftTier.COMMON.value[1]),
    (TheftTier.UNCOMMON.value[0], TheftTier.UNCOMMON.value[1]),
    (TheftTier.RARE.value[0], TheftTier.RARE.value[1]),
    (TheftTier.SUPER_RARE.value[0], TheftTier.SUPER_RARE.value[1]),
]

THEFT_TIER_WEIGHTS = [
    TheftTier.COMMON.value[2],
    TheftTier.UNCOMMON.value[2],
    TheftTier.RARE.value[2],
    TheftTier.SUPER_RARE.value[2],
]


def success_rate(target_balance: int) -> float:
    """The chance a steal works: richer targets are easier."""
    wealth = min(target_balance / WEALTH_FOR_FULL_BONUS, 1)
    return BASE_SUCCESS_RATE + WEALTH_BONUS * wealth


def stealable(target_balance: int) -> float:
    """The part of a wallet a steal takes its share from: all of it up to
    TAPER_FROM, then TAPER_RATE of each coin above."""
    if target_balance <= TAPER_FROM:
        return target_balance
    return TAPER_FROM + (target_balance - TAPER_FROM) * TAPER_RATE


def max_take(thief_balance: int) -> int:
    """The most a thief can try for: they must be able to pay the penalty."""
    return int(thief_balance / FAIL_PENALTY)


def amount_at_stake(target_balance: int, thief_balance: int, rng: random.Random) -> int:
    """What this attempt goes for: won on success, and the basis of the penalty."""
    low, high = rng.choices(THEFT_TIERS, weights=THEFT_TIER_WEIGHTS, k=1)[0]
    take = int(stealable(target_balance) * rng.uniform(low, high))
    return max(1, min(take, MAX_TAKE, max_take(thief_balance), target_balance))


def penalty(take: int, thief_balance: int) -> int:
    """What getting caught costs, paid to the target."""
    return min(int(take * FAIL_PENALTY), thief_balance)


def thief_ready_at(last_attempt: datetime | None) -> datetime | None:
    return last_attempt + STEAL_COOLDOWN if last_attempt else None


def target_ready_at(last_stolen_from: datetime | None) -> datetime | None:
    return last_stolen_from + STOLEN_FROM_COOLDOWN if last_stolen_from else None


def take_range(target_balance: int, thief_balance: int) -> tuple[int, int, int]:
    """(usual low, usual high, most) a steal can go for: the common tier's
    range, and the rarest tier's top, after every cap."""

    def capped(share: float) -> int:
        take = int(stealable(target_balance) * share)
        return max(1, min(take, MAX_TAKE, max_take(thief_balance), target_balance))

    common_low, common_high = THEFT_TIERS[0]
    return capped(common_low), capped(common_high), capped(THEFT_TIERS[-1][1])
