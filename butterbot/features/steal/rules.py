"""Steal odds and amounts, with no Discord or database code. Randomness is passed in."""

import random
from datetime import datetime

from butterbot.features.economy import buffs as buff_rules
from butterbot.features.economy.buffs import Buff
from butterbot.features.steal.config import (
    BASE_SUCCESS_RATE,
    FAIL_PENALTY,
    MAX_SUCCESS_RATE,
    MAX_TAKE,
    STEAL_COOLDOWN,
    STOLEN_FROM_COOLDOWN,
    TAPER_FROM,
    TAPER_RATE,
    THEFT_TIER_WEIGHTS,
    THEFT_TIERS,
    WEALTH_BONUS,
    WEALTH_FOR_FULL_BONUS,
)


def success_rate(
    target_balance: int, thief_buffs: dict[str, Buff], target_buffs: dict[str, Buff]
) -> tuple[float, float]:
    """(base rate, final rate). Richer targets are easier; buffs adjust it."""
    wealth = min(target_balance / WEALTH_FOR_FULL_BONUS, 1)
    base = BASE_SUCCESS_RATE + WEALTH_BONUS * wealth
    final = buff_rules.apply(base, thief_buffs, "steal_success")
    final = buff_rules.apply(final, target_buffs, "steal_resistance")
    return base, min(final, MAX_SUCCESS_RATE)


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
