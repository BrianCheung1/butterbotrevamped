"""Posts a copy of the database to the Backups notification channel every
night, so the game data survives losing the server. The owner picks the
channel in /notifications, and can post one now with /backup."""

import asyncio
import io
import os
import sqlite3
from datetime import UTC, datetime, time

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import embeds
from butterbot.core.checks import is_owner_check
from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.core.scheduling import keep_running
from butterbot.features.backups import rules
from butterbot.features.backups.rules import Snapshot, size_text
from butterbot.features.backups.views import backup_embed, too_big_embed

logger = setup_logger("Backups")

KEY = "backups_channel_id"
NIGHTLY = time(4, 45, tzinfo=UTC)  # after the midnight jobs, a quiet hour
DEV_GUILD = discord.Object(int(os.getenv("DEV_GUILD_ID")))


async def snapshot(conn: aiosqlite.Connection, now: datetime) -> Snapshot:
    """A consistent, checked, gzipped copy of the live database."""
    copy = sqlite3.connect(":memory:", check_same_thread=False)
    try:
        await conn.backup(copy)  # safe while the bot keeps writing
        return await asyncio.to_thread(rules.pack, copy, now)
    finally:
        copy.close()


class Backups(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        if self.bot.application_id is not None:  # not in tests
            self.nightly.start()

    async def cog_unload(self) -> None:
        self.nightly.cancel()

    async def _channels(self) -> list:
        channels = []
        for channel_id in await self.bot.channels.repo.everywhere(KEY):
            channel = self.bot.get_channel(channel_id)
            if channel is None:
                try:
                    channel = await self.bot.fetch_channel(channel_id)
                except discord.HTTPException:
                    logger.warning(f"Backups channel {channel_id} is gone")
                    continue
            channels.append(channel)
        return channels

    async def post_backup(self, reason: str = "Nightly backup") -> int:
        """Snapshot the database and post it to every backups channel.
        Returns how many channels got it."""
        channels = await self._channels()
        if not channels:
            return 0
        snap = await snapshot(self.bot.database.connection, utcnow())
        if not snap.fits:
            logger.warning(
                f"Backup is {size_text(snap.size)}, too big for Discord; not posted"
            )
        posted = 0
        for channel in channels:
            try:
                if snap.fits:
                    file = discord.File(io.BytesIO(snap.data), snap.filename())
                    await channel.send(embed=backup_embed(snap, reason), file=file)
                else:
                    await channel.send(embed=too_big_embed(snap))
                posted += 1
            except discord.HTTPException as e:
                logger.error(f"Couldn't post the backup in {channel.id}: {e}")
        if snap.fits:
            logger.info(
                f"Backup posted to {posted} channel(s): {size_text(snap.size)}, "
                f"{snap.players} players"
            )
        return posted

    @tasks.loop(time=NIGHTLY)
    @keep_running
    async def nightly(self) -> None:
        await self.post_backup()

    @nightly.before_loop
    async def _wait_until_ready(self) -> None:
        await self.bot.wait_until_ready()

    @app_commands.command(
        name="backup", description="Post a database backup now (bot owner only)."
    )
    @app_commands.guilds(DEV_GUILD)
    @app_commands.check(is_owner_check)
    async def backup(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        posted = await self.post_backup(
            reason=f"Posted by {interaction.user.mention} with /backup"
        )
        if posted:
            embed = embeds.make(
                f"🗄️ Backup posted to {posted} channel(s)",
                color=embeds.Color.SUCCESS,
            )
        else:
            embed = embeds.error_embed(
                "No backup channel works yet. Connect 🗄️ Backups in "
                "/notifications (it needs Attach Files there)."
            )
        await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot) -> None:
    await bot.add_cog(Backups(bot))
