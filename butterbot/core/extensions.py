"""Finds every cog module the bot loads, for startup and the /reload command."""

import os

FEATURES = os.path.join("butterbot", "features")


def discover() -> list[str]:
    """Each module under cogs/ (files starting with _ are skipped), then each
    butterbot/features/<feature>/cog.py. Paths are relative to the bot's folder."""
    old = [
        os.path.splitext(os.path.join(root, file))[0].replace(os.sep, ".")
        for root, _, files in os.walk("cogs")
        for file in files
        if file.endswith(".py") and not file.startswith("_")
    ]
    features = [
        os.path.join(root, "cog").replace(os.sep, ".")
        for root, _, files in os.walk(FEATURES)
        if "cog.py" in files
    ]
    return sorted(old) + sorted(features)


def module_name(cog: str) -> str:
    """A name typed in /load or /unload: 'economy.give' or 'butterbot.features.x.cog'."""
    return cog if cog.startswith("butterbot.") else f"cogs.{cog}"
