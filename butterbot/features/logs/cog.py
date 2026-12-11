"""Server logs: every message to the log file, and member, role and message
changes to the server's mod log channel.

Messages with attachments or stickers are also saved to the database and kept
in a small cache, so a delete log can still show what was attached.
"""

from datetime import datetime, timedelta

import discord
from discord.ext import commands, tasks

from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.features.channels.service import ChannelService
from butterbot.features.logs import views
from butterbot.features.logs.cache import CachedMessage, MessageCache
from butterbot.features.logs.repository import MessageLogRepository

logger = setup_logger("MessageLogger")

KEEP_SAVED_MESSAGES = timedelta(days=30)


class Logs(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.channels: ChannelService = bot.channels
        self.repo: MessageLogRepository = bot.message_logs
        self.cache = MessageCache()

    async def cog_load(self) -> None:
        start_jobs(self.bot, self.forget_old_messages)

    def cog_unload(self) -> None:
        self.forget_old_messages.cancel()
        self.cache.clear()

    # Daily, and once at each start.
    @tasks.loop(hours=24)
    @keep_running
    async def forget_old_messages(self) -> None:
        dropped = await self.repo.prune(utcnow() - KEEP_SAVED_MESSAGES)
        if dropped:
            logger.info(f"Forgot {dropped} saved message(s) older than 30 days")

    async def _post(self, guild: discord.Guild | None, embed: discord.Embed) -> None:
        try:
            await self.channels.mod_log(guild, embed)
        except Exception:
            logger.exception("Couldn't post to the mod log")

    # ---------------- Messages ----------------

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.guild:
            return
        logger.info(views.console_line(message, datetime.now().strftime("%I:%M:%S:%p")))
        if not message.attachments and not message.stickers:
            return
        attachments = [a.url for a in message.attachments]
        self.cache.add(message.id, CachedMessage(message.content, attachments))
        try:
            await self.repo.save(
                message.id,
                message.guild.id,
                message.channel.id,
                message.author.id,
                message.content,
                attachments,
                message.created_at,
            )
        except Exception:
            logger.exception(f"Couldn't save message {message.id}")

    @commands.Cog.listener()
    async def on_message_edit(
        self, before: discord.Message, after: discord.Message
    ) -> None:
        if before.author.bot or not before.guild or before.content == after.content:
            return
        await self._post(before.guild, views.message_edited(before, after))
        self.cache.edit(after.id, after.content)
        try:
            await self.repo.edited(after.id, before.content, after.content, utcnow())
        except Exception:
            logger.exception(f"Couldn't record the edit of {after.id}")

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if message.author.bot or not message.guild:
            return
        cached = self.cache.pop(message.id)
        content = cached.content if cached else message.content
        attachments = cached.attachments if cached else []
        await self._post(
            message.guild, views.message_deleted(message, content, attachments)
        )
        try:
            await self.repo.deleted(message.id, utcnow())
        except Exception:
            logger.exception(f"Couldn't mark {message.id} deleted")

    # ---------------- Members ----------------

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        await self._post(member.guild, views.member_joined(member))

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        await self._post(member.guild, views.member_left(member))

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User) -> None:
        await self._post(guild, views.member_banned(user))

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User) -> None:
        await self._post(guild, views.member_unbanned(user))

    # ---------------- Roles ----------------

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role) -> None:
        await self._post(role.guild, views.role_created(role))

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        await self._post(role.guild, views.role_deleted(role))

    @commands.Cog.listener()
    async def on_guild_role_update(
        self, before: discord.Role, after: discord.Role
    ) -> None:
        changes = views.role_changes(before, after)
        if changes:
            await self._post(after.guild, views.role_updated(after, changes))


async def setup(bot) -> None:
    await bot.add_cog(Logs(bot))
