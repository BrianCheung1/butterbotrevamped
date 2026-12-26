"""Server logs: every message to the log file, and member (joins, leaves, bans,
mutes), role and message changes to the server's mod log channel.

Messages with attachments or stickers are also saved to the database and kept
in a small cache, so a delete log can still show what was attached.
"""

import asyncio
from datetime import timedelta

import discord
from discord.ext import commands, tasks

from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.features.channels import rules as events
from butterbot.features.channels.service import ChannelService
from butterbot.features.logs import rules, views
from butterbot.features.logs.cache import CachedMessage, MessageCache
from butterbot.features.logs.repository import MessageLogRepository

logger = setup_logger("MessageLogger")

KEEP_SAVED_MESSAGES = timedelta(days=30)
AUDIT_LOG_DELAY = 1.0  # seconds to wait for the audit log entry
AUDIT_LOG_WINDOW = timedelta(seconds=30)  # an entry this recent is the one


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
        """Deletes saved messages older than 30 days."""
        dropped = await self.repo.prune(utcnow() - KEEP_SAVED_MESSAGES)
        if dropped:
            logger.info(f"Forgot {dropped:,} saved messages older than 30 days")

    async def _post(self, guild: discord.Guild | None, event: str, build) -> None:
        """Post `build()`'s embed if the server logs `event` (see
        ChannelService.mod_log; `build` may be async)."""
        try:
            await self.channels.mod_log(guild, event, build)
        except Exception:
            logger.exception("Couldn't post to the mod log")

    # ---------------- Messages ----------------

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.guild:
            return
        logger.info(views.console_line(message, utcnow().strftime("%I:%M:%S:%p")))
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
        await self._post(
            before.guild,
            events.EDITS,
            lambda: (
                views.message_edited(before, after),
                views.jump_to(after.jump_url),
            ),
        )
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
            message.guild,
            events.DELETES,
            lambda: views.message_deleted(message, content, attachments),
        )
        try:
            await self.repo.deleted(message.id, utcnow())
        except Exception:
            logger.exception(f"Couldn't mark {message.id} deleted")

    # ---------------- Members ----------------

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        await self._post(
            member.guild, events.JOINS, lambda: views.member_joined(member)
        )

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        await self._post(member.guild, events.LEAVES, lambda: views.member_left(member))

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User) -> None:
        await self._post(guild, events.BANS, lambda: views.member_banned(user))

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User) -> None:
        await self._post(guild, events.BANS, lambda: views.member_unbanned(user))

    @commands.Cog.listener()
    async def on_member_update(
        self, before: discord.Member, after: discord.Member
    ) -> None:
        """Mutes and unmutes: from /mute, /unmute or Discord's own Timeout."""
        change = rules.timeout_change(
            before.timed_out_until, after.timed_out_until, utcnow()
        )
        if change is None:
            return

        async def build() -> discord.Embed:
            moderator, reason = await self._from_audit_log(
                after.guild,
                discord.AuditLogAction.member_update,
                after.id,
                lambda entry: hasattr(entry.after, "timed_out_until"),
            )
            if change == rules.MUTED:
                return views.member_muted(
                    after, after.timed_out_until, moderator, reason
                )
            return views.member_unmuted(after, moderator, reason)

        await self._post(after.guild, events.MUTES, build)

    async def _from_audit_log(
        self,
        guild: discord.Guild,
        action: discord.AuditLogAction,
        target_id: int,
        matches=lambda entry: True,
    ) -> tuple[discord.abc.User | None, str | None]:
        """Who did `action` to `target_id` and why, from the audit log; (None,
        None) when the bot can't read it or finds no recent entry."""
        await asyncio.sleep(AUDIT_LOG_DELAY)  # the entry lands just after the event
        try:
            async for entry in guild.audit_logs(limit=5, action=action):
                recent = utcnow() - entry.created_at < AUDIT_LOG_WINDOW
                target = getattr(entry.target, "id", None) == target_id
                if recent and target and matches(entry):
                    return entry.user, entry.reason
        except discord.HTTPException:
            pass  # no View Audit Log permission
        return None, None

    # ---------------- Roles ----------------

    async def _post_role(
        self, role: discord.Role, action: discord.AuditLogAction, embed_for
    ) -> None:
        """Post `embed_for(who did it)`, reading the audit log only when the
        server logs role changes."""

        async def build() -> discord.Embed:
            moderator, _ = await self._from_audit_log(role.guild, action, role.id)
            return embed_for(moderator)

        await self._post(role.guild, events.ROLES, build)

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role) -> None:
        await self._post_role(
            role,
            discord.AuditLogAction.role_create,
            lambda by: views.role_created(role, by),
        )

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        await self._post_role(
            role,
            discord.AuditLogAction.role_delete,
            lambda by: views.role_deleted(role, by),
        )

    @commands.Cog.listener()
    async def on_guild_role_update(
        self, before: discord.Role, after: discord.Role
    ) -> None:
        changes = views.role_changes(before, after)
        if changes:
            await self._post_role(
                after,
                discord.AuditLogAction.role_update,
                lambda by: views.role_updated(after, changes, by),
            )


async def setup(bot) -> None:
    await bot.add_cog(Logs(bot))
