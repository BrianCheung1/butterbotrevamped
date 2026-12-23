"""What the bot is working on right now (a command, a click on a panel, a
scheduled job), so an error logged anywhere during it can say who, where and
what: the error log adds these to its card.

Set once where the work starts (the command check, a panel's click check,
`keep_running`); kept in a contextvar, so each command and click has its own,
and tasks it starts (a screen still loading in the background) keep it."""

from contextvars import ContextVar
from dataclasses import dataclass

import discord


@dataclass(frozen=True)
class Activity:
    during: str  # "/tft stats", "Refresh on StatsScreen", "Scheduled job Tft.refresh"
    user: str | None = None  # "@mention (name)"
    where: str | None = None  # "#channel in Server", or "DMs"
    options: str | None = None  # what they typed: "name: bob, tag: na1"


_current: ContextVar[Activity | None] = ContextVar("activity", default=None)


def current() -> Activity | None:
    return _current.get()


def start(activity: Activity) -> None:
    _current.set(activity)


def who(interaction: discord.Interaction) -> str | None:
    user = getattr(interaction, "user", None)
    return f"{user.mention} ({user})" if user is not None else None


def place(interaction: discord.Interaction) -> str:
    """'#channel in Server', or 'DMs'."""
    channel = getattr(getattr(interaction, "channel", None), "mention", None) or "DMs"
    guild = getattr(interaction, "guild", None)
    return f"{channel} in {guild.name}" if guild else channel


def from_interaction(
    interaction: discord.Interaction, during: str, options: str | None = None
) -> Activity:
    return Activity(during, who(interaction), place(interaction), options or None)


def clicked(view, interaction: discord.Interaction) -> Activity:
    """A click on a panel: 'Refresh on StatsScreen'."""
    pressed = (interaction.data or {}).get("custom_id")
    item = next(
        (i for i in view.walk_children() if getattr(i, "custom_id", None) == pressed),
        None,
    )
    name = getattr(item, "label", None) or getattr(item, "placeholder", None)
    what = f"{name} on" if name else "A click on"
    return from_interaction(interaction, f"{what} {type(view).__name__}")
