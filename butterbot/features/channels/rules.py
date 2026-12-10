"""The channels a server can point the bot at, with no Discord or database code."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ChannelType:
    key: str  # the guild_settings column
    name: str
    emoji: str
    description: str


TYPES = (
    ChannelType("interest_channel_id", "Interest", "🏦", "Daily bank interest"),
    ChannelType("patchnotes_channel_id", "Patch Notes", "🛠️", "Bot update notes"),
    ChannelType(
        "leaderboard_announcements_channel_id",
        "Leaderboard Announcements",
        "🏆",
        "The daily leaderboards",
    ),
    ChannelType(
        "mod_log_channel_id", "Mod Logs", "🔨", "Member, role and message logs"
    ),
)
BY_KEY = {t.key: t for t in TYPES}


class UnknownChannelType(ValueError):
    def __init__(self, key: str) -> None:
        super().__init__(f"Unknown channel type {key!r}")


def channel_type(key: str) -> ChannelType:
    """The channel type for a settings column. Raises UnknownChannelType."""
    try:
        return BY_KEY[key]
    except KeyError:
        raise UnknownChannelType(key) from None
