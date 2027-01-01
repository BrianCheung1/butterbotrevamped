"""The channels a server can point the bot at, with no Discord or database code."""

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class Event:
    """One thing a notification posts, which a server can turn off."""

    key: str  # saved in the type's events column
    name: str
    emoji: str


JOINS, LEAVES, BANS, MUTES = "joins", "leaves", "bans", "mutes"
EDITS, DELETES, ROLES = "edits", "deletes", "roles"
MOD_LOG_EVENTS = (
    Event(JOINS, "Joins", "📥"),
    Event(LEAVES, "Leaves", "📤"),
    Event(BANS, "Bans and unbans", "🔨"),
    Event(MUTES, "Mutes and unmutes", "🔇"),
    Event(EDITS, "Edited messages", "✏️"),
    Event(DELETES, "Deleted messages", "🗑️"),
    Event(ROLES, "Role changes", "🎭"),
)
ALL_EVENTS = frozenset(e.key for e in MOD_LOG_EVENTS)  # the mod log's

# The nightly posts in the Daily leaderboards channel, each from its own feature.
SERVER_BOARDS, VALORANT_BOARD, LOTTERY_DRAW = "server", "valorant", "lottery"
TFT_BOARD = "tft"
LEADERBOARD_EVENTS = (
    Event(SERVER_BOARDS, "Server leaderboards", "🏆"),
    Event(VALORANT_BOARD, "Valorant leaderboard", "🎯"),
    Event(TFT_BOARD, "TFT leaderboard", "🧩"),
    Event(LOTTERY_DRAW, "Lottery draw", "🎟️"),
)


@dataclass(frozen=True)
class ChannelType:
    key: str  # the guild_settings column
    name: str
    emoji: str
    about: str  # what gets posted and when
    note: str = ""  # how to set it up
    private: bool = False  # only mods should see it
    owner_only: bool = False  # only the bot owner sees it on the panel
    needs_files: bool = False  # posts attachments: needs Attach Files too
    events: tuple[Event, ...] = ()  # what it posts, each turned on or off
    events_column: str | None = None  # where the chosen events are saved

    @property
    def description(self) -> str:
        """What it posts and how to set it up, for the /settings notifications panel."""
        return f"{self.about} {self.note}".strip()


MOD_LOG = "mod_log_channel_id"
SERVERS = "servers_channel_id"
ERROR_LOG = "error_log_channel_id"
LEADERBOARDS = "leaderboard_announcements_channel_id"
OWNER_NOTE = "Only you, the bot owner, see this option."
TYPES = (
    ChannelType(
        "patchnotes_channel_id",
        "Patch notes",
        "🛠️",
        "New features and fixes, posted when an update ships.",
    ),
    ChannelType(
        LEADERBOARDS,
        "Daily leaderboards",
        "🏆",
        "The top players, the Valorant and TFT leaderboards and the lottery draw "
        "every night, with a dropdown to switch boards.",
        "Choose which in the menu below.",
        events=LEADERBOARD_EVENTS,
        events_column="leaderboard_events",
    ),
    ChannelType(
        "interest_channel_id",
        "Bank interest",
        "🏦",
        "A note every night when everyone's bank interest is paid.",
    ),
    ChannelType(
        MOD_LOG,
        "Mod log",
        "🔨",
        "Joins, leaves, bans, mutes, role changes, and edited or deleted messages.",
        "Choose which in the menu below.",
        private=True,
        events=MOD_LOG_EVENTS,
        events_column="mod_log_events",
    ),
    ChannelType(
        "error_log_channel_id",
        "Error log",
        "🚨",
        "Commands that failed and why, and other bot errors.",
        OWNER_NOTE,
        private=True,
        owner_only=True,
    ),
    ChannelType(
        "crash_log_channel_id",
        "Crash log",
        "💥",
        "A note each time the bot starts, saying whether it stopped cleanly or "
        "crashed (with the crash), plus Discord connection problems and long "
        "reconnects.",
        f"Until it's set, these go to the error log. {OWNER_NOTE}",
        private=True,
        owner_only=True,
    ),
    ChannelType(
        "backups_channel_id",
        "Backups",
        "🗄️",
        "A copy of the bot's database every 6 hours, so little is "
        "lost if the server goes down.",
        "It holds every player's game data: use a channel only you can see. "
        + OWNER_NOTE,
        private=True,
        owner_only=True,
        needs_files=True,
    ),
    ChannelType(
        SERVERS,
        "Servers",
        "🌐",
        "A note when Butterbot joins or leaves a server: its name, members, "
        "owner and who added it.",
        f"Until it's set, these go to the error log. {OWNER_NOTE}",
        private=True,
        owner_only=True,
    ),
)
BY_KEY = {t.key: t for t in TYPES}


def keys(options: tuple[Event, ...]) -> frozenset[str]:
    return frozenset(e.key for e in options)


def parse_events(
    saved: str | None, options: tuple[Event, ...] = MOD_LOG_EVENTS
) -> frozenset[str]:
    """The events a server posts, from its saved text. Never set (None): all
    of them. Names no longer known are dropped."""
    if saved is None:
        return keys(options)
    return frozenset(saved.split(",")) & keys(options)


def format_events(chosen, options: tuple[Event, ...] = MOD_LOG_EVENTS) -> str | None:
    """The text to save for a choice of events: None when it's all of them, so
    a server that never chose keeps getting every event."""
    chosen = frozenset(chosen) & keys(options)
    if chosen == keys(options):
        return None
    return ",".join(e.key for e in options if e.key in chosen)


def events_summary(
    chosen: frozenset[str], options: tuple[Event, ...] = MOD_LOG_EVENTS
) -> str:
    """One line on what a notification posts, for the panel."""
    if chosen == keys(options):
        return "All events"
    if not chosen:
        return "No events: nothing is posted"
    return ", ".join(e.name for e in options if e.key in chosen)


class State(Enum):
    ON = "on"
    OFF = "off"
    GONE = "gone"  # its channel was deleted


def state(channel_id: int | None, exists: bool) -> State:
    """Whether a notification is on, off, or set to a channel that's gone."""
    if channel_id is None:
        return State.OFF
    return State.ON if exists else State.GONE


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
