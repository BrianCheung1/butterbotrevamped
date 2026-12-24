"""TFT's rank emblems beside rank names (images in emojis/, made by
tools/tft_emojis.py, uploaded by core.app_emojis at startup). Returns "" until
the emoji is loaded, so the rank still reads alone."""

from butterbot.core.app_emojis import get


def rank(label: str | None) -> str:
    """A rank's emblem by its name ("Gold II", "Master")."""
    tier = (label or "").split(" ")[0].lower()
    return get(f"tft_{tier}") if tier else ""
