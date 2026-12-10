import sqlite3
from datetime import datetime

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

from butterbot.core.embeds import Color, Icon, make
from logger import setup_logger

logger = setup_logger("CommandEvents")


class CommandEvents(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        bot.tree.on_error = self.on_app_command_error

    @commands.Cog.listener()
    async def on_app_command_completion(
        self, interaction: discord.Interaction, command: app_commands.Command
    ) -> None:
        """
        Triggered when a slash command has been successfully executed.
        """
        executed_command = f"/{command.qualified_name}"
        user = interaction.user
        now = datetime.now().strftime("%I:%M:%S:%p")

        GREEN = "\x1b[32m"
        RESET = "\x1b[0m"

        if interaction.guild:
            guild_name = interaction.guild.name
            channel_name = (
                interaction.channel.name
                if isinstance(interaction.channel, discord.TextChannel)
                else "Unknown"
            )
            log_msg = f"{GREEN}[{guild_name}][#{channel_name}][{now}] {user}: {executed_command} Successfully executed.{RESET}"
        else:
            log_msg = f"{GREEN}[DMs][{now}] {user}: {executed_command} Successfully executed.{RESET}"

        logger.info(log_msg)

    @commands.Cog.listener()
    async def on_app_command_error(
        self, interaction: discord.Interaction, error: AppCommandError
    ) -> None:
        """
        Triggered when an error occurs while executing a slash command.
        Handles known error types with user-friendly messages.
        Unknown errors are logged in full for debugging.
        """
        # A cog's own error handler already answered this one.
        if interaction.extras.get("error_handled"):
            return

        command_name = (
            f"/{interaction.command.name}" if interaction.command else "/unknown"
        )
        user = interaction.user
        now = datetime.now().strftime("%I:%M:%S:%p")

        RED = "\x1b[31m"
        RESET = "\x1b[0m"

        if interaction.guild:
            guild_name = interaction.guild.name
            channel_name = (
                interaction.channel.name
                if isinstance(interaction.channel, discord.TextChannel)
                else "Unknown"
            )
            log_msg = f"{RED}[{guild_name}][#{channel_name}][{now}] {user}: ERROR in {command_name} — {error}{RESET}"
        else:
            log_msg = (
                f"{RED}[DMs][{now}] {user}: ERROR in {command_name} — {error}{RESET}"
            )

        logger.error(log_msg, exc_info=True)

        # Ensure we can respond — defer if not already done
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)

        # Unwrap the original exception if discord.py wrapped it.
        # CommandInvokeError wraps whatever your command raised, so we need
        # the original to check isinstance against our own exception types.
        original = getattr(error, "original", error)

        if isinstance(error, CommandOnCooldown):
            message = (
                f"This command is on cooldown. Try again in {error.retry_after:.1f}s."
            )
        elif isinstance(error, (MissingPermissions, CheckFailure)):
            message = "You don't have permission to use this command."
        elif isinstance(error, BotMissingPermissions):
            message = "I don't have the permissions I need to do that."
        elif isinstance(original, sqlite3.OperationalError):
            # Already logged by db_error_handler; just tell the user.
            if "database is locked" in str(original).lower():
                message = "The database is busy. Please try again in a moment."
            else:
                message = "A database error occurred. Please try again in a moment."
        elif isinstance(original, sqlite3.DatabaseError):
            logger.critical(
                f"Critical database error in {command_name}: {original}",
                exc_info=True,
            )
            message = "A serious database error occurred. Please contact an admin."
        else:
            message = "Something went wrong running that command. Please try again."

        await interaction.followup.send(
            embed=make(
                f"{Icon.FAILURE} Something went wrong",
                description=message,
                color=Color.FAILURE,
            ),
            ephemeral=True,
        )


async def setup(bot) -> None:
    await bot.add_cog(CommandEvents(bot))
