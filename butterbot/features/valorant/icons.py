"""Valorant's emojis beside names: agents, ranks and guns (images in emojis/,
made by tools/valorant_emojis.py, uploaded by core.app_emojis at startup).
Each returns "" until the emoji is loaded, so the name still reads alone."""

import re

from butterbot.core.app_emojis import get
from butterbot.features.valorant import rules


def _slug(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def agent(name: str | None) -> str:
    return get(f"agent_{_slug(name)}")


def gun(name: str | None) -> str:
    return get(f"gun_{_slug(name)}")


def rank(name: str | None) -> str:
    """A rank's badge by name ("Diamond 2"); Unrated gets the unranked one."""
    value = rules.rank_value(name or "")
    # RANK_ORDER counts one above the API's tier numbers (Iron 1 is tier 3).
    return get(f"rank_{max(value - 1, 0)}") if value >= 0 else ""


def pi() -> str:
    return get("pi")


def blaze() -> str:
    """4/20s: a leaf on green (tools/score_emojis.py)."""
    return get("blaze")


def goose_egg() -> str:
    """0-kill games: an egg with a 0 on grey (tools/score_emojis.py)."""
    return get("goose_egg")
