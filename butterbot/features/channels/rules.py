"""The channels a server can point the bot at, with no Discord or database code."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ChannelType:
    key: str  # the guild_settings column
    name: str
    emoji: str
    description: str  # what gets posted and when, shown on the /channels panel
    private: bool = False  # only mods should see it


TYPES = (
    ChannelType(
        "patchnotes_channel_id",
        "Patch notes",
        "🛠️",
        "New features and fixes, posted when an update ships.",
    ),
    ChannelType(
        "leaderboard_announcements_channel_id",
        "Daily leaderboards",
        "🏆",
        "The top players at midnight UTC, with a dropdown to switch boards.",
    ),
    ChannelType(
        "interest_channel_id",
        "Bank interest",
        "🏦",
        "A note at midnight UTC when everyone's bank interest is paid.",
    ),
    ChannelType(
        "mod_log_channel_id",
        "Mod log",
        "🔨",
        "Joins, leaves, role changes, and edited or deleted messages.",
        private=True,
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


# Permission names the bot needs to post an announcement, as discord.py spells
# them, with how they're named in Discord's settings.
NEEDED = {
    "view_channel": "View Channel",
    "send_messages": "Send Messages",
    "embed_links": "Embed Links",
}
NEEDED_IN_THREADS = {
    "view_channel": "View Channel",
    "send_messages_in_threads": "Send Messages in Threads",
    "embed_links": "Embed Links",
}


def missing_permissions(perms, in_thread: bool = False) -> list[str]:
    """The permissions from NEEDED that `perms` lacks, by their Discord names."""
    needed = NEEDED_IN_THREADS if in_thread else NEEDED
    return [label for name, label in needed.items() if not getattr(perms, name)]
