"""/stats, /leaderboard, and the daily leaderboard post at midnight UTC."""

import datetime

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.features.stats.repository import LEADERBOARDS, StatsRepository
from butterbot.features.stats.views import (
    LeaderboardView,
    game_stats_embed,
    work_stats_embed,
)
from logger import setup_logger

logger = setup_logger("Leaderboard")


def human_ids(guild: discord.Guild | None) -> set[int] | None:
    """The server's members who aren't bots, or None outside a server."""
    if guild is None:
        return None
    return {m.id for m in guild.members if not m.bot}


class Stats(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.repo: StatsRepository = bot.stats

    @app_commands.command(
        name="stats", description="Check your stats or someone else's."
    )
    @app_commands.describe(
        user="The user to check stats for",
        stat_type="Which stats to view (game or work)",
    )
    @app_commands.choices(
        stat_type=[
            app_commands.Choice(name="Game Stats", value="game"),
            app_commands.Choice(name="Work Stats", value="work"),
        ]
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def stats(
        self,
        interaction: discord.Interaction,
        user: discord.User | None = None,
        stat_type: app_commands.Choice[str] | None = None,
    ) -> None:
        user = user or interaction.user
        if stat_type is not None and stat_type.value == "work":
            embed = work_stats_embed(
                user,
                await self.repo.work_stats(user.id),
                await self.repo.equipped(user.id),
            )
        else:
            embed = game_stats_embed(user, await self.repo.game_stats(user.id))
        await interaction.response.send_message(embed=embed)


class Leaderboard(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.repo: StatsRepository = bot.stats
        self.daily_post.start()

    def cog_unload(self) -> None:
        self.daily_post.cancel()

    @app_commands.command(name="leaderboard", description="View the leaderboard")
    @app_commands.choices(
        leaderboard_type=[
            app_commands.Choice(name="Balance", value="balance"),
            app_commands.Choice(name="Mining Level", value="mining_level"),
            app_commands.Choice(name="Fishing Level", value="fishing_level"),
            app_commands.Choice(name="Bank Balance", value="bank_balance"),
        ]
    )
    async def leaderboard(
        self,
        interaction: discord.Interaction,
        leaderboard_type: app_commands.Choice[str],
    ) -> None:
        await interaction.response.defer()
        rows = await self.repo.leaderboard(
            leaderboard_type.value, human_ids(interaction.guild)
        )
        view = LeaderboardView(
            rows, leaderboard_type.value, interaction.guild, owner=interaction.user
        )
        view.message = await interaction.followup.send(
            embed=view.embed(), view=view, wait=True
        )

    @tasks.loop(time=datetime.time(0, 0, tzinfo=datetime.UTC))
    async def daily_post(self) -> None:
        for guild in self.bot.guilds:
            channel_id = await self.bot.database.guild_db.get_channel(
                guild_id=guild.id, channel_type="leaderboard_announcements_channel_id"
            )
            channel = guild.get_channel(channel_id) if channel_id else None
            if channel is None:
                continue
            members = human_ids(guild)
            for kind in LEADERBOARDS:
                rows = await self.repo.leaderboard(kind, members)
                view = LeaderboardView(rows, kind, guild, owner=None, timeout=86400)
                try:
                    view.message = await channel.send(embed=view.embed(), view=view)
                except discord.HTTPException as e:
                    logger.error(
                        f"Failed to send leaderboard to channel {channel_id} "
                        f"in guild {guild.id}: {e}"
                    )
        logger.info("Daily leaderboard sent.")

    @daily_post.before_loop
    async def _wait_until_ready(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot) -> None:
    await bot.add_cog(Stats(bot))
    await bot.add_cog(Leaderboard(bot))
