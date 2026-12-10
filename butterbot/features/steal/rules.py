"""Steal odds and amounts, with no Discord or database code. Randomness is passed in."""

import random
from datetime import datetime

from butterbot.features.economy import buffs as buff_rules
from butterbot.features.economy.buffs import Buff
from butterbot.features.steal.config import (
    BASE_SUCCESS_RATE,
    EXTRA_WEALTH_CAP,
    EXTRA_WEALTH_MULTIPLIER,
    LARGE_BALANCE_MULTIPLIER,
    LARGE_BALANCE_THRESHOLD,
    STEAL_AMOUNT_RANGE,
    STEAL_COOLDOWN,
    STOLEN_FROM_COOLDOWN,
    THEFT_TIER_WEIGHTS,
    THEFT_TIERS,
    WEALTH_FACTOR_CAP,
    WEALTH_MULTIPLIER,
)


def success_rate(
    target_balance: int, thief_buffs: dict[str, Buff], target_buffs: dict[str, Buff]
) -> tuple[float, float]:
    """(base rate, final rate). Richer targets are easier; buffs adjust it."""
    wealth = min(target_balance / WEALTH_FACTOR_CAP, 1)
    extra_wealth = min(target_balance / EXTRA_WEALTH_CAP, 1)
    base = (
        BASE_SUCCESS_RATE
        + WEALTH_MULTIPLIER * wealth
        + EXTRA_WEALTH_MULTIPLIER * extra_wealth
    )
    final = buff_rules.apply(base, thief_buffs, "steal_success")
    final = buff_rules.apply(final, target_buffs, "steal_resistance")
    return base, final


def amount_stolen(target_balance: int, rng: random.Random) -> int:
    low, high = rng.choices(THEFT_TIERS, weights=THEFT_TIER_WEIGHTS, k=1)[0]
    percent = rng.uniform(low, high)
    if target_balance > LARGE_BALANCE_THRESHOLD:
        percent *= LARGE_BALANCE_MULTIPLIER
    return min(max(1, int(target_balance * percent)), target_balance)


def amount_lost(thief_balance: int, rng: random.Random) -> int:
    return min(int(thief_balance * rng.uniform(*STEAL_AMOUNT_RANGE)), thief_balance)


def thief_ready_at(last_attempt: datetime | None) -> datetime | None:
    return last_attempt + STEAL_COOLDOWN if last_attempt else None


def target_ready_at(last_stolen_from: datetime | None) -> datetime | None:
    return last_stolen_from + STOLEN_FROM_COOLDOWN if last_stolen_from else None
