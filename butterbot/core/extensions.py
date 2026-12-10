"""Finds every cog module the bot loads, for startup and the /reload command."""

import os

FEATURES = os.path.join("butterbot", "features")


def features() -> list[str]:
    """The feature folders that have a cog, such as 'economy'."""
    return sorted(
        name
        for name in os.listdir(FEATURES)
        if os.path.isfile(os.path.join(FEATURES, name, "cog.py"))
    )


def discover() -> list[str]:
    """butterbot.features.<feature>.cog for every feature, relative to the bot's folder."""
    return [f"butterbot.features.{name}.cog" for name in features()]


def module_name(cog: str) -> str:
    """A name typed in /load, /unload or /reload: a feature ('economy') or a full
    module path ('butterbot.features.economy.cog')."""
    return cog if cog.startswith("butterbot.") else f"butterbot.features.{cog}.cog"
