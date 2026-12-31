"""Mining, fishing and shop rules, with no Discord or database code.

Randomness comes from a `random.Random` passed in, so tests can seed it.
"""

import random
from dataclasses import dataclass
from enum import Enum

from butterbot.features.economy import rules as economy_rules
from butterbot.features.economy import titles
from butterbot.features.work.catalog import (
    FISHING_RARITY_TIERS,
    MINING_RARITY_TIERS,
    SHOP_ITEMS,
)

LEVEL_BONUS = 0.02  # value bonus per work level
# Total XP to reach level L is LEVEL_XP_SCALE * (L - 1) ** LEVEL_XP_POWER. At
# about 7.5 XP a click that's ~1,000 clicks to level 10 and ~100,000 to level
# 70, the last tool tier: about six months at half an hour a day.
LEVEL_XP_SCALE = 52
LEVEL_XP_POWER = 2.27
CLICK_COOLDOWN = 1.5  # seconds between work clicks
CAPTCHA_EVERY = (20, 30)  # clicks between captchas, picked at random
# Each right answer in a row moves the next captcha CAPTCHA_STEP clicks further
# off, up to CAPTCHA_MAX_STEPS times (60-70 clicks); a wrong answer starts over.
CAPTCHA_STEP = 10
CAPTCHA_MAX_STEPS = 4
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
    """2% of the base value per level, plus the tool's bonus."""
    level_bonus = int(base_value * (level * LEVEL_BONUS)) if level else 0
    tool_bonus = int(base_value * tool_bonus_pct)
    return Pay(level_bonus, tool_bonus, base_value + level_bonus + tool_bonus)


def xp_for_level(level: int) -> int:
    """Total XP needed to reach `level` (level 1 needs none)."""
    return int(LEVEL_XP_SCALE * max(level - 1, 0) ** LEVEL_XP_POWER)


def next_level_xp(level: int) -> int:
    """Total XP at which `level` ends and the next one starts."""
    return xp_for_level(level + 1)


def level_progress(level: int, xp: int) -> tuple[int, int]:
    """(XP earned in this level, XP this level takes), for a progress bar.
    `xp` is the running total, so the bar starts where the level started."""
    start = xp_for_level(level)
    return max(xp - start, 0), next_level_xp(level) - start


def level_for_xp(xp: int) -> int:
    """The level a total of `xp` reaches."""
    level = 1
    while xp >= xp_for_level(level + 1):
        level += 1
    return level


def captcha_threshold(rng: random.Random, passed: int = 0) -> int:
    """Clicks until the next captcha, after `passed` right answers in a row."""
    extra = CAPTCHA_STEP * min(max(passed, 0), CAPTCHA_MAX_STEPS)
    low, high = CAPTCHA_EVERY
    return rng.randint(low + extra, high + extra)


def captcha_penalty(failures: int) -> int:
    """Seconds of cooldown after `failures` wrong answers in a row (1 or more)."""
    return min(CAPTCHA_PENALTY * 2 ** max(failures - 1, 0), CAPTCHA_PENALTY_CAP)


# ---------------- Shop catalog ----------------

TOOL_TYPES = ("pickaxe", "fishingrod")
TOOL_LEVEL_STAT = {"pickaxe": "mining_level", "fishingrod": "fishing_level"}


def all_items() -> list[tuple[str, dict]]:
    """Every item as (key, data): bank_upgrade, pickaxe_wooden, title_..."""
    items = [(k, v) for k, v in SHOP_ITEMS.items() if k != "tools"]
    for tool_type, variants in SHOP_ITEMS["tools"].items():
        items += [(f"{tool_type}_{k}", v) for k, v in variants.items()]
    return items + titles.shop_items()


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
    return economy_rules.bank_upgrade_price(bank_level)


# ---------------- Shop screen ----------------

# Category key -> (emoji, title, one-line summary). Keys match category_of().
SHOP_CATEGORIES = {
    "pickaxe": ("⛏️", "Pickaxes", "+25% to +400% mining pay"),
    "fishingrod": ("🎣", "Fishing rods", "+25% to +400% fishing pay"),
    "bank": ("🏦", "Bank", "More space in your bank, earning more interest"),
    "title": ("🏷️", "Titles", "Show off: a title next to your name"),
}
CONFIRM_ABOVE = 100_000  # purchases above this ask for a confirm click


def category_of(key: str) -> str:
    return "bank" if key == "bank_upgrade" else key.split("_", 1)[0]


def items_in(category: str) -> list[tuple[str, dict]]:
    return [(k, d) for k, d in all_items() if category_of(k) == category]


@dataclass(frozen=True)
class ShopState:
    """What the shop needs to know about one player."""

    wallet: int
    bank_level: int
    levels: dict[str, int]  # "mining_level" / "fishing_level" -> level
    owned: frozenset[str]  # tools in the inventory
    equipped: frozenset[str]
    titles: frozenset[str] = frozenset()  # title keys owned
    shown_title: str | None = None


class ItemStatus(Enum):
    BUY = "buy"
    TOO_POOR = "too_poor"
    LOCKED = "locked"
    OWNED = "owned"
    EQUIPPED = "equipped"
    MAXED = "maxed"


def price_of(key: str, state: ShopState) -> int:
    if key == "bank_upgrade":
        return bank_upgrade_price(state.bank_level)
    return item(key)["price"]


def required_level(key: str) -> tuple[str, int] | None:
    """(level stat, level) a tool needs, or None."""
    if not is_tool(key):
        return None
    return TOOL_LEVEL_STAT[tool_type(key)], item(key).get("level_required", 0)


def item_status(key: str, state: ShopState) -> ItemStatus:
    owned_title = titles.from_shop_key(key)
    if owned_title is not None and owned_title.key in state.titles:
        shown = owned_title.key == state.shown_title
        return ItemStatus.EQUIPPED if shown else ItemStatus.OWNED
    if is_tool(key):
        if key in state.equipped:
            return ItemStatus.EQUIPPED
        if key in state.owned:
            return ItemStatus.OWNED
        stat, level = required_level(key)
        if state.levels.get(stat, 0) < level:
            return ItemStatus.LOCKED
    if key == "bank_upgrade" and state.bank_level >= economy_rules.MAX_BANK_LEVEL:
        return ItemStatus.MAXED
    if price_of(key, state) > state.wallet:
        return ItemStatus.TOO_POOR
    return ItemStatus.BUY
