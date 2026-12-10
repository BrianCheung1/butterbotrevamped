"""The channels a server can point the bot at, with no Discord or database code."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ChannelType:
    key: str  # the guild_settings column
    name: str
    emoji: str
    description: str  # what gets posted and when, shown on the /channels panel
    private: bool = False  # only mods should see it
    owner_only: bool = False  # only the bot owner sees it on the panel
    needs_files: bool = False  # posts attachments: needs Attach Files too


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
        "The top players and the lottery draw at midnight UTC, with a "
        "dropdown to switch boards.",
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
    ChannelType(
        "error_log_channel_id",
        "Error log",
        "🚨",
        "Commands that failed and why, and other bot errors. "
        "Only you, the bot owner, see this option.",
        private=True,
        owner_only=True,
    ),
    ChannelType(
        "crash_log_channel_id",
        "Crash log",
        "💥",
        "A note each time the bot starts, saying whether it stopped cleanly or "
        "crashed (with the crash), plus Discord connection problems and long "
        "reconnects. Until it's set, these go to the error log. "
        "Only you, the bot owner, see this option.",
        private=True,
        owner_only=True,
    ),
    ChannelType(
        "backups_channel_id",
        "Backups",
        "🗄️",
        "A copy of the bot's database every night at 04:45 UTC, so nothing is "
        "lost if the server goes down. It holds every player's game data: use "
        "a channel only you can see. Only you, the bot owner, see this option.",
        private=True,
        owner_only=True,
        needs_files=True,
    ),
)
BUTTONS_PER_ROW = 5
BY_KEY = {t.key: t for t in TYPES}


def visible_types(owner: bool) -> tuple[ChannelType, ...]:
    """The types shown on someone's panel: owner-only ones just for the owner."""
    return tuple(t for t in TYPES if owner or not t.owner_only)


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


def missing_permissions(
    perms, in_thread: bool = False, files: bool = False
) -> list[str]:
    """The permissions from NEEDED that `perms` lacks, by their Discord names.
    `files`: the type posts attachments, so Attach Files is needed too."""
    needed = dict(NEEDED_IN_THREADS if in_thread else NEEDED)
    if files:
        needed["attach_files"] = "Attach Files"
    return [label for name, label in needed.items() if not getattr(perms, name)]
