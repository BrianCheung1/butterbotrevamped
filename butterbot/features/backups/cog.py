"""Posts a copy of the database to the Backups notification channel every
6 hours, so losing the server loses at most that much. The owner picks the
channel in /settings notifications, and can post one now with /backup."""

import io
from datetime import UTC, time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import cache, embeds
from butterbot.core.checks import owner_command
from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.features.backups.repository import snapshot
from butterbot.features.backups.rules import size_text
from butterbot.features.backups.views import backup_embed, too_big_embed

logger = setup_logger("Backups")

KEY = "backups_channel_id"
COUNTS_CACHE = "backup_counts"  # the last backup's counts, for the changes
# Every 6 hours, starting after the midnight jobs (04:45 is a quiet hour).
TIMES = [time(hour, 45, tzinfo=UTC) for hour in (4, 10, 16, 22)]


class Backups(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        start_jobs(self.bot, self.nightly)

    async def cog_unload(self) -> None:
        self.nightly.cancel()

    async def _channels(self) -> list:
        channels, missing = await self.bot.channels.channels_for(self.bot, KEY)
        for channel_id in missing:
            logger.warning(f"Backups channel {channel_id} is gone")
        return channels

    async def post_backup(self, reason: str = "Backup every 6 hours") -> int:
        """Snapshot the database and post it to every backups channel.
        Returns how many channels got it."""
        channels = await self._channels()
        if not channels:
            return 0
        snap = await snapshot(self.bot.database.connection, utcnow())
        before = await cache.kept(COUNTS_CACHE)
        if not isinstance(before, dict):
            before = None
        if not snap.fits:
            logger.warning(
                f"Backup is {size_text(snap.size)}, too big for Discord; not posted"
            )
        posted = 0
        for channel in channels:
            try:
                if snap.fits:
                    embed = backup_embed(snap, reason, before)
                    for name, data in snap.parts():  # the embed goes with the first
                        file = discord.File(io.BytesIO(data), name)
                        await channel.send(embed=embed, file=file)
                        embed = None
                else:
                    await channel.send(embed=too_big_embed(snap, before))
                posted += 1
            except discord.HTTPException as e:
                logger.error(f"Couldn't post the backup in {channel.id}: {e}")
        if posted:
            await cache.keep(COUNTS_CACHE, snap.counts)  # the next one compares
        if snap.fits:
            logger.info(
                f"Backup posted to {embeds.plural(posted, 'channel')}: {size_text(snap.size)}"
                f"{f' in {snap.part_count} parts' if snap.part_count > 1 else ''}, "
                f"{snap.players} players"
            )
        return posted

    @tasks.loop(time=TIMES)
    @keep_running
    async def nightly(self) -> None:
        """Posts a copy of the database to the backup channel every 6 hours."""
        await self.post_backup()

    @nightly.before_loop
    async def _wait_until_ready(self) -> None:
        await self.bot.wait_until_ready()

    @owner_command
    @app_commands.command(name="backup", description="Post a database backup now.")
    async def backup(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        posted = await self.post_backup(
            reason=f"Posted by {interaction.user.mention} with /backup"
        )
        if not posted:
            await refuse(
                interaction,
                "No backup channel works yet. Connect 🗄️ Backups in "
                "/settings notifications (it needs Attach Files there).",
            )
            return
        embed = embeds.make(
            f"🗄️ Backup posted to {embeds.plural(posted, 'channel')}",
            color=embeds.Color.SUCCESS,
        )
        await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot) -> None:
    await bot.add_cog(Backups(bot))
