"""Mining, fishing and shop rules, with no Discord or database code.

Randomness comes from a `random.Random` passed in, so tests can seed it.
"""

import random
from dataclasses import dataclass
from enum import Enum

from constants.fishing_config import FISHING_RARITY_TIERS
from constants.mining_config import MINING_RARITY_TIERS
from constants.shop_config import SHOP_ITEMS

LEVEL_BONUS = 0.10  # value bonus per work level
CAPTCHA_EVERY = (20, 30)  # clicks between captchas, picked at random
CAPTCHA_PENALTY = 300  # seconds for the first wrong answer, doubling after
CAPTCHA_PENALTY_CAP = 3600
SESSION_TIMEOUT = 900


class WorkType(Enum):
    MINING = "mining"
    FISHING = "fishing"

    @property
    def title(self) -> str:
        return self.value.capitalize()

    @property
    def tool_type(self) -> str:
        return "pickaxe" if self is WorkType.MINING else "fishingrod"

    @property
    def emoji(self) -> str:
        return "⛏️" if self is WorkType.MINING else "🎣"

    @property
    def past_tense(self) -> str:
        return "mined" if self is WorkType.MINING else "fished"

    @property
    def command(self) -> str:
        return "mine" if self is WorkType.MINING else "fish"

    @property
    def again_label(self) -> str:
        return "Mine Again" if self is WorkType.MINING else "Fish Again"

    @property
    def tiers(self) -> dict:
        return MINING_RARITY_TIERS if self is WorkType.MINING else FISHING_RARITY_TIERS


# ---------------- One round of work ----------------


@dataclass(frozen=True)
class Catch:
    item: str
    value: int
    xp: int


def roll_catch(kind: WorkType, rng: random.Random) -> Catch:
    tiers = kind.tiers
    names = list(tiers)
    rarity = rng.choices(names, [tiers[n]["weight"] for n in names])[0]
    tier = tiers[rarity]
    return Catch(
        item=rng.choice(tier["items"]),
        value=rng.randint(*tier["value_range"]),
        xp=rng.randint(5, 10),
    )


@dataclass(frozen=True)
class Pay:
    level_bonus: int
    tool_bonus: int
    total: int


def pay(base_value: int, level: int, tool_bonus_pct: float) -> Pay:
    """10% of the base value per level, plus the tool's bonus."""
    level_bonus = int(base_value * (level * LEVEL_BONUS)) if level else 0
    tool_bonus = int(base_value * tool_bonus_pct)
    return Pay(level_bonus, tool_bonus, base_value + level_bonus + tool_bonus)


def xp_gain(base_xp: int, multiplier: float) -> tuple[int, int]:
    """(bonus from an XP buff, total XP)."""
    total = int(base_xp * multiplier)
    return total - base_xp, total


def next_level_xp(level: int, base_xp: int = 100, power: float = 2.5) -> int:
    """XP needed to finish `level`: 100 * level^2.5."""
    return int(base_xp * (level**power))


def captcha_threshold(rng: random.Random) -> int:
    return rng.randint(*CAPTCHA_EVERY)


def captcha_penalty(failures: int) -> int:
    """Seconds of cooldown after `failures` wrong answers in a row (1 or more)."""
    return min(CAPTCHA_PENALTY * 2 ** max(failures - 1, 0), CAPTCHA_PENALTY_CAP)


# ---------------- Shop catalog ----------------

TOOL_TYPES = ("pickaxe", "fishingrod")
TOOL_LEVEL_STAT = {"pickaxe": "mining_level", "fishingrod": "fishing_level"}


def all_items() -> list[tuple[str, dict]]:
    """Every item as (key, data): bank_upgrade, pickaxe_wooden, exp_exp_boost_50..."""
    items = [(k, v) for k, v in SHOP_ITEMS.items() if k not in ("tools", "buffs")]
    for tool_type, variants in SHOP_ITEMS["tools"].items():
        items += [(f"{tool_type}_{k}", v) for k, v in variants.items()]
    for category, buffs in SHOP_ITEMS["buffs"].items():
        items += [(f"{category}_{k}", v) for k, v in buffs.items()]
    return items


_CATALOG = dict(all_items())


def item(key: str) -> dict | None:
    return _CATALOG.get(key)


def is_tool(key: str) -> bool:
    return key.split("_", 1)[0] in TOOL_TYPES and key in _CATALOG


def tool_type(key: str) -> str:
    return key.split("_", 1)[0]


def tool_bonus(key: str | None) -> float:
    data = item(key) if key else None
    return data.get("bonus", 0.0) if data else 0.0


def tool_display_name(key: str) -> str:
    try:
        kind, material = key.lower().split("_", 1)
    except ValueError:
        return key
    if kind == "pickaxe":
        return f"{material.capitalize()} Pickaxe"
    if kind == "fishingrod":
        return f"{material.capitalize()} Fishing Rod"
    return key


def bank_upgrade_price(bank_level: int) -> int:
    data = SHOP_ITEMS["bank_upgrade"]
    return data["base_price"] + (max(1, bank_level) - 1) * data["price_increment"]
