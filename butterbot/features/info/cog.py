"""/help, /ping, /invite and /bot-stats."""

import asyncio
from collections import defaultdict

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.checks import owner_command
from butterbot.features.info import botstats, repository
from butterbot.features.info.botstats import format_uptime  # noqa: F401
from butterbot.features.info.help import (
    CATEGORIES,
    HelpView,
    category_of,
    overview_embed,
)


def command_groups(tree: app_commands.CommandTree) -> dict[str, list]:
    """Global commands by feature, in the order /help shows them."""
    grouped = defaultdict(list)
    for cmd in tree.walk_commands():
        if isinstance(cmd, app_commands.Command):
            grouped[category_of(cmd)].append(cmd)
    order = list(CATEGORIES)
    return dict(
        sorted(
            grouped.items(),
            key=lambda kv: order.index(kv[0]) if kv[0] in order else len(order),
        )
    )


class Info(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    @app_commands.command(name="help", description="Browse the bot's commands.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def help_command(self, interaction: discord.Interaction) -> None:
        groups = command_groups(self.bot.tree)
        view = HelpView(interaction.user.id, groups)
        await interaction.response.send_message(
            embed=overview_embed(groups, self.bot.version), view=view
        )
        view.message = await interaction.original_response()

    @app_commands.command(name="ping", description="Check the bot's latency.")
    async def ping(self, interaction: discord.Interaction) -> None:
        text = f"Latency: **{self.bot.latency * 1000:.0f} ms**"
        if self.bot.version:
            text += f"\nVersion: **v{self.bot.version}** (`/patchnotes`)"
        await interaction.response.send_message(
            embed=embeds.info("🏓 Pong!", description=text)
        )

    @app_commands.command(name="invite", description="Get the bot's invite link.")
    async def invite(self, interaction: discord.Interaction) -> None:
        app = await self.bot.application_info()
        url = discord.utils.oauth_url(
            client_id=app.id,
            permissions=discord.Permissions(administrator=True),
            scopes=("bot", "applications.commands"),
        )
        await interaction.response.send_message(
            embed=embeds.info(
                "💌 Invite me!", description=f"[Add the bot to your server]({url})"
            )
        )

    @owner_command
    @app_commands.command(name="bot-stats", description="Show the bot's stats.")
    async def stats(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        bot = self.bot
        version = await asyncio.to_thread(botstats.version)
        data = await repository.collect_data(
            bot.database.connection, getattr(bot, "db_path", None)
        )
        usage = getattr(bot, "command_usage", None)
        all_time = await usage.totals() if usage else None
        pages = {
            "overview": botstats.overview_embed(bot),
            "system": botstats.system_embed(bot, version),
            "data": botstats.data_embed(bot, data),
            "commands": botstats.commands_embed(
                bot, command_groups(bot.tree), all_time
            ),
        }
        view = botstats.BotStatsView(interaction.user.id, pages)
        view.message = await interaction.followup.send(
            embed=view.embed(), view=view, wait=True
        )


async def setup(bot) -> None:
    await bot.add_cog(Info(bot))
