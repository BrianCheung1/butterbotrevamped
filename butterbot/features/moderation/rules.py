"""Mute rules, with no Discord code."""

from datetime import timedelta

MAX_MUTE = timedelta(days=28)  # Discord's longest timeout
MAX_MINUTES = int(MAX_MUTE.total_seconds() // 60)
DEFAULT_MUTE = timedelta(hours=1)  # no duration given: short, so a slip is cheap
MAX_REASON = 500
# The /mute duration menu: (label, minutes)
DURATIONS = [
    ("5 minutes", 5), ("10 minutes", 10), ("30 minutes", 30), ("1 hour", 60),
    ("6 hours", 6 * 60), ("1 day", 24 * 60), ("3 days", 3 * 24 * 60),
    ("1 week", 7 * 24 * 60), ("28 days (the most)", MAX_MINUTES),
]  # fmt: skip


def mute_length(minutes: int | None) -> timedelta:
    """No duration means an hour."""
    if minutes is None:
        return DEFAULT_MUTE
    return min(timedelta(minutes=minutes), MAX_MUTE)


def clean_reason(reason: str) -> str:
    reason = reason.strip() or "No reason provided"
    return reason if len(reason) <= MAX_REASON else reason[: MAX_REASON - 1] + "…"


def refusal(
    target_id: int,
    moderator_id: int,
    bot_id: int,
    owner_id: int | None,
    *,
    action: str = "mute",
    outranked: bool = False,
) -> str | None:
    """Why this member can't be muted (or unmuted), or None if they can.
    `outranked`: the target's highest role is at or above the moderator's.
    The caller leaves it False for the server owner and the bot owner."""
    if target_id == moderator_id:
        return f"You can't {action} yourself."
    if target_id == bot_id:
        return f"You can't {action} the bot."
    if target_id == owner_id:
        return f"You can't {action} the server owner."
    if outranked:
        return (
            f"You can't {action} someone whose highest role is the same as or "
            "above yours."
        )
    return None
