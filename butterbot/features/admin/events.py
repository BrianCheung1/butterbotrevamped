"""Logs every slash command and answers failed ones with an error card; does
the same for a failed button, menu or form on any panel."""

import sqlite3

import discord
from discord import app_commands
from discord.app_commands import (
    AppCommandError,
    BotMissingPermissions,
    CheckFailure,
    CommandOnCooldown,
    MissingPermissions,
)
from discord.ext import commands

from butterbot.core import activity
from butterbot.core.clock import utcnow
from butterbot.core.embeds import Color, Icon, make
from butterbot.core.logger import setup_logger
from butterbot.core.replies import send_private

logger = setup_logger("CommandEvents")

GREEN = "\x1b[32m"
RED = "\x1b[31m"
RESET = "\x1b[0m"


def where(interaction: discord.Interaction) -> str:
    """[Server][#channel][time] or [DMs][time], for the console log."""
    now = utcnow().strftime("%I:%M:%S:%p")
    if interaction.guild is None:
        return f"[DMs][{now}]"
    channel = getattr(interaction.channel, "name", None) or "Unknown"
    return f"[{interaction.guild.name}][#{channel}][{now}]"


def error_message(error: Exception) -> str:
    """What the user is told. Raw exception text is never shown to them."""
    original = getattr(error, "original", error)
    if isinstance(error, CommandOnCooldown):
        return f"This command is on cooldown. Try again in {error.retry_after:.1f}s."
    if isinstance(error, (MissingPermissions, CheckFailure)):
        return "You don't have permission to use this command."
    if isinstance(error, BotMissingPermissions):
        return "I don't have the permissions I need to do that."
    if isinstance(original, sqlite3.OperationalError):
        if "database is locked" in str(original).lower():
            return "The database is busy. Please try again in a moment."
        return "A database error occurred. Please try again in a moment."
    if isinstance(original, sqlite3.DatabaseError):
        return "A serious database error occurred. Please contact an admin."
    return "Something went wrong running that command. Please try again."


def command_name(data: dict) -> str:
    """'valorant stats' from a slash command's interaction data."""
    parts = [data.get("name", "unknown")]
    options = data.get("options") or []
    while options and options[0].get("type") in (1, 2):  # subcommand (group)
        parts.append(options[0]["name"])
        options = options[0].get("options") or []
    return " ".join(parts)


def options_text(data: dict) -> str:
    """'amount: 5k, game: slots' from a slash command's interaction data."""
    options = data.get("options") or []
    while options and options[0].get("type") in (1, 2):  # subcommand (group)
        options = options[0].get("options") or []
    return ", ".join(f"{o['name']}: {o.get('value')}" for o in options)


CLICK_FAILED = (
    "That didn't work, and it's been reported. Try again in a moment, or run "
    "the command again."
)


def click_name(view, interaction: discord.Interaction, item=None) -> str:
    """'Refresh on StatsScreen', or 'Form BetForm', for the error log."""
    if isinstance(view, discord.ui.Modal):
        return f"Form {type(view).__name__}"
    label = getattr(item, "label", None) or getattr(item, "placeholder", None)
    if label is None and item is not None:
        label = getattr(getattr(item, "item", None), "label", None)  # a DynamicItem
    where = type(view).__name__
    return f"{label} on {where}" if label else f"A click on {where}"


# Refusals the user caused (on cooldown, not allowed). Logged as warnings so
# they don't reach the error log.
USER_ERRORS = (CommandOnCooldown, MissingPermissions, CheckFailure)


class CommandEvents(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        bot.tree.on_error = self.on_app_command_error
        # Count each command as it starts, so a command that shows the counts
        # (/bot-stats) includes itself.
        bot.tree.interaction_check = self._count_use

    async def cog_load(self) -> None:
        # Every panel's and form's failures, unless the class answers its own
        # (the heist lobby): discord.py's default only logs "Ignoring
        # exception in view", and the player sees "This interaction failed".
        self._defaults = (discord.ui.view.BaseView.on_error, discord.ui.Modal.on_error)
        cog = self

        async def view_error(view, interaction, error, item=None, /) -> None:
            await cog.on_click_error(view, interaction, error, item)

        async def form_error(form, interaction, error, /) -> None:
            await cog.on_click_error(form, interaction, error)

        discord.ui.view.BaseView.on_error = view_error
        discord.ui.Modal.on_error = form_error

    async def cog_unload(self) -> None:
        self.bot.tree.__dict__.pop("interaction_check", None)
        defaults = getattr(self, "_defaults", None)
        if defaults is not None:
            discord.ui.view.BaseView.on_error, discord.ui.Modal.on_error = defaults

    async def on_click_error(
        self, view, interaction: discord.Interaction, error: Exception, item=None
    ) -> None:
        """A button, menu or form failed: log it like a failed command, count
        it, and tell the player privately."""
        name = click_name(view, interaction, item)
        if hasattr(self.bot, "command_errors"):
            self.bot.command_errors += 1
        logger.error(
            f"{RED}{where(interaction)} {interaction.user}: ERROR in {name} — "
            f"{error}{RESET}",
            exc_info=error,
            extra={
                "command": name,
                "user": activity.who(interaction),
                "where": activity.place(interaction),
                "options": None,
            },
        )
        if isinstance(error, sqlite3.DatabaseError) and not isinstance(
            error, sqlite3.OperationalError
        ):
            logger.critical(f"Critical database error in {name}: {error}")
        embed = make(
            f"{Icon.FAILURE} Something went wrong",
            description=CLICK_FAILED,
            color=Color.FAILURE,
        )
        try:
            await send_private(interaction, embed)
        except discord.HTTPException:
            pass  # the click expired; the error is already logged

    async def _count_use(self, interaction: discord.Interaction) -> bool:
        if interaction.type is discord.InteractionType.application_command:
            name = command_name(interaction.data or {})
            # Anything logged while it runs says who ran it, where and how.
            activity.start(
                activity.from_interaction(
                    interaction, f"/{name}", options_text(interaction.data or {})
                )
            )
            uses = getattr(self.bot, "command_uses", None)
            if uses is not None:
                uses[name] += 1
            await self._record(name)
        return True  # never blocks a command

    @commands.Cog.listener()
    async def on_app_command_completion(
        self, interaction: discord.Interaction, command: app_commands.Command
    ) -> None:
        logger.info(
            f"{GREEN}{where(interaction)} {interaction.user}: "
            f"/{command.qualified_name} Successfully executed.{RESET}"
        )

    async def _record(self, name: str, error: bool = False) -> None:
        """All-time counts for /bot-stats; never gets in a command's way."""
        repo = getattr(self.bot, "command_usage", None)
        if repo is None:
            return
        try:
            if error:
                await repo.record_error(name)
            else:
                await repo.record_use(name)
        except Exception as e:
            logger.warning(f"Couldn't record /{name}: {e}")

    async def on_app_command_error(
        self, interaction: discord.Interaction, error: AppCommandError
    ) -> None:
        # A cog's own error handler already answered this one: a refusal
        # (not enough money), not a failure, so it isn't counted either.
        if interaction.extras.get("error_handled"):
            return
        name = (
            f"/{interaction.command.qualified_name}"
            if interaction.command
            else "/unknown"
        )
        if isinstance(error, USER_ERRORS) and not isinstance(
            error, BotMissingPermissions
        ):  # a cooldown or a missing permission: the player's, not the bot's
            logger.warning(f"{where(interaction)} {interaction.user}: {name} — {error}")
        else:
            if hasattr(self.bot, "command_errors"):
                self.bot.command_errors += 1
            if interaction.command:
                await self._record(interaction.command.qualified_name, error=True)
            logger.error(
                f"{RED}{where(interaction)} {interaction.user}: ERROR in {name} — "
                f"{error}{RESET}",
                exc_info=error,
                # For the error log's card.
                extra={
                    "command": name,
                    "user": activity.who(interaction),
                    "where": activity.place(interaction),
                    "options": options_text(interaction.data or {}),
                },
            )
        original = getattr(error, "original", error)
        if isinstance(original, sqlite3.DatabaseError) and not isinstance(
            original, sqlite3.OperationalError
        ):
            logger.critical(f"Critical database error in {name}: {original}")

        embed = make(
            f"{Icon.FAILURE} Something went wrong",
            description=error_message(error),
            color=Color.FAILURE,
        )
        try:
            await send_private(interaction, embed)
        except discord.HTTPException:
            pass  # the interaction expired; the error is already logged
