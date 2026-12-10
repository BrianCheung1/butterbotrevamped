"""Steal tuning: cooldowns, minimum balance, success odds and theft tiers."""

import datetime
from enum import Enum

STEAL_COOLDOWN = datetime.timedelta(hours=1)
STOLEN_FROM_COOLDOWN = datetime.timedelta(hours=3)
MIN_BALANCE_TO_STEAL = 100_000

# Success: 40% against a 100k wallet, rising to 60% at 5M or more. Buffs
# multiply it, up to MAX_SUCCESS_RATE.
BASE_SUCCESS_RATE = 0.40
WEALTH_BONUS = 0.20
WEALTH_FOR_FULL_BONUS = 5_000_000
MAX_SUCCESS_RATE = 0.75

# The take is a share of the target's wallet. Above TAPER_FROM, only
# TAPER_RATE of each extra coin counts, so there's no cliff, and MAX_TAKE caps it.
TAPER_FROM = 1_000_000
TAPER_RATE = 0.1
MAX_TAKE = 250_000

# Getting caught costs the thief this much times what they tried to take, paid
# to the target. With success at most 60%, a steal never pays on average
# without a buff: 0.6 * take - 0.4 * 1.5 * take = 0.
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


class StealEventType(Enum):
    """Steal event types for stats tracking."""

    STEAL_SUCCESS = "steal_success"
    STEAL_FAIL = "steal_fail"
    VICTIM_SUCCESS = "victim_success"
    VICTIM_FAIL = "victim_fail"
