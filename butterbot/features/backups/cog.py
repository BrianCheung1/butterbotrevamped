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
from butterbot.features.backups import rules
from butterbot.features.backups.repository import snapshot
from butterbot.features.backups.rules import size_text
from butterbot.features.backups.views import backup_embed, too_big_embed

logger = setup_logger("Backups")


class PartlyPosted(Exception):
    """Some of a backup's parts were posted, then one failed."""


KEY = "backups_channel_id"
TOO_LARGE = 413  # HTTP status for a file over the limit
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
        if not snap.fits():
            logger.warning(
                f"Backup is {size_text(snap.size)}, too big for Discord; not posted"
            )
        posted, used = 0, None
        for channel in channels:
            try:
                used = await self._post_to(channel, snap, reason, before)
                posted += 1
            except (discord.HTTPException, PartlyPosted) as e:
                logger.error(f"Couldn't post the backup in {channel.id}: {e}")
        if posted:
            await cache.keep(COUNTS_CACHE, snap.counts)  # the next one compares
        if used:
            parts = snap.part_count(used)
            logger.info(
                f"Backup posted to {embeds.plural(posted, 'channel')}: {size_text(snap.size)}"
                f"{f' in {parts} parts' if parts > 1 else ''}, "
                f"{snap.players} players"
            )
        return posted

    async def _post_to(self, channel, snap, reason, before) -> int | None:
        """Post the backup in parts of Discord's size limit; in the old,
        smaller parts if Discord refuses one as too big. Returns the part
        size used, or None when it was too big to post at all."""
        if snap.fits():
            try:
                return await self._send_parts(channel, snap, reason, before)
            except discord.HTTPException as e:
                if e.status != TOO_LARGE:
                    raise
                logger.warning(f"Discord refused a backup part as too big: {e}")
            if snap.fits(rules.OLD_UPLOAD):
                return await self._send_parts(
                    channel, snap, reason, before, rules.OLD_UPLOAD
                )
        await channel.send(embed=too_big_embed(snap, before))
        return None

    async def _send_parts(self, channel, snap, reason, before, limit=None) -> int:
        """The backup in parts of `limit`, the embed with the first. A
        refused first part posts nothing, so it can be tried again."""
        limit = limit or rules.MAX_UPLOAD
        embed = backup_embed(snap, reason, before, limit)
        for i, (name, data) in enumerate(snap.parts(limit)):
            try:
                await channel.send(
                    embed=embed, file=discord.File(io.BytesIO(data), name)
                )
            except discord.HTTPException as e:
                if i:  # some parts went: a retry would post a second copy
                    raise PartlyPosted(f"part {i + 1} failed: {e}") from e
                raise
            embed = None
        return limit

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
