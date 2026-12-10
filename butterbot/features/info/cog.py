"""/help, /ping, /invite and /bot-stats."""

import platform
from collections import defaultdict
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.features.info.help import (
    CATEGORIES,
    HelpView,
    category_of,
    overview_embed,
)


def format_uptime(elapsed: timedelta) -> str:
    """3d 4h 5m 6s, leaving out leading zero units."""
    seconds = int(elapsed.total_seconds())
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    parts = [(days, "d"), (hours, "h"), (minutes, "m"), (seconds, "s")]
    while len(parts) > 1 and parts[0][0] == 0:
        parts.pop(0)
    return " ".join(f"{value}{unit}" for value, unit in parts)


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

    @app_commands.command(name="help", description="Browse the bot's commands")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def help_command(self, interaction: discord.Interaction) -> None:
        groups = command_groups(self.bot.tree)
        view = HelpView(interaction.user.id, groups)
        await interaction.response.send_message(embed=overview_embed(groups), view=view)
        view.message = await interaction.original_response()

    @app_commands.command(name="ping", description="Get the bot's latency.")
    async def ping(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=embeds.info(
                "🏓 Pong!", description=f"Latency: **{self.bot.latency * 1000:.0f} ms**"
            )
        )

    @app_commands.command(name="invite", description="Get the bot's invite link")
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

    @app_commands.command(name="bot-stats", description="Show stats of the bot.")
    @app_commands.check(is_owner_or_mod_check)
    async def stats(self, interaction: discord.Interaction) -> None:
        bot = self.bot
        commands_count = sum(
            isinstance(c, app_commands.Command) for c in bot.tree.walk_commands()
        )
        embed = embeds.info(f"{embeds.Icon.STATS} {bot.user.display_name} stats")
        embed.set_thumbnail(url=bot.user.display_avatar.url)
        fields = {
            "🏓 Ping": f"{bot.latency * 1000:.0f} ms",
            "🌐 Servers": f"{len(bot.guilds):,}",
            "👥 Members": f"{sum(g.member_count or 0 for g in bot.guilds):,}",
            "⏱️ Uptime": format_uptime(datetime.now() - bot.start_time),
            "🧩 Features": str(len(bot.cogs)),
            "⌨️ Commands": str(commands_count),
            "🐍 Python": platform.python_version(),
            "📦 discord.py": discord.__version__,
        }
        for name, value in fields.items():
            embed.add_field(name=name, value=value)
        await interaction.response.send_message(embed=embed)


async def setup(bot) -> None:
    await bot.add_cog(Info(bot))
