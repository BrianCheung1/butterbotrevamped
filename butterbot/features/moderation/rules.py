"""Mute rules, with no Discord code."""

from datetime import timedelta

MAX_MUTE = timedelta(days=28)  # Discord's longest timeout
MAX_MINUTES = int(MAX_MUTE.total_seconds() // 60)
MAX_REASON = 500


def mute_length(minutes: int | None) -> timedelta:
    """No duration means as long as Discord allows."""
    if minutes is None:
        return MAX_MUTE
    return min(timedelta(minutes=minutes), MAX_MUTE)


def clean_reason(reason: str) -> str:
    reason = reason.strip() or "No reason provided"
    return reason if len(reason) <= MAX_REASON else reason[: MAX_REASON - 1] + "…"


def refusal(
    target_id: int, moderator_id: int, bot_id: int, owner_id: int | None
) -> str | None:
    """Why this member can't be muted, or None if they can."""
    if target_id == moderator_id:
        return "You can't mute yourself."
    if target_id == bot_id:
        return "You can't mute the bot."
    if target_id == owner_id:
        return "You can't mute the server owner."
    return None
