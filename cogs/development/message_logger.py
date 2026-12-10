import json
from datetime import datetime

import discord
from discord.ext import commands

from butterbot.core.embeds import Color, clip, make
from logger import setup_logger
from utils.channels import send_to_mod_log

logger = setup_logger("MessageLogger")


class MessageLogger(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.message_cache = {}
        self.cache_limit = 2000

    def cog_unload(self):
        self.message_cache.clear()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        timestamp = datetime.now().strftime("%I:%M:%S:%p")

        if message.guild:
            guild_name = message.guild.name
            channel_name = f"#{message.channel.name}"
            prefix = f"[{guild_name}][{channel_name}]"
        else:
            author_tag = f"{message.author.name}#{message.author.discriminator}"
            prefix = f"[DM][{author_tag}]"

        user_display = message.author.display_name

        if message.content.strip():
            content_to_log = message.content
        else:
            parts = []
            # Add attachments URLs if any
            if message.attachments:
                parts.extend(a.url for a in message.attachments)
            # Add sticker names if any
            if message.stickers:
                parts.extend(
                    f"[Sticker: {sticker.name}]" for sticker in message.stickers
                )

            content_to_log = " ".join(parts)

        log_line = f"{prefix}[{timestamp}] {user_display}: {content_to_log}"

        logger.info(log_line)

        if not message.attachments and not message.stickers:
            return

        self.message_cache[message.id] = {
            "content": message.content,
            "author_id": message.author.id,
            "attachments": [a.url for a in message.attachments],
            "stickers": [sticker.name for sticker in message.stickers],
            "channel_id": message.channel.id,
        }

        if len(self.message_cache) > self.cache_limit:
            self.message_cache.pop(next(iter(self.message_cache)))

        await self.save_message_to_db(message)

    async def save_message_to_db(self, message: discord.Message):
        try:
            await self.bot.database.message_db.log_new_message(
                message.id,
                message.guild.id,
                message.channel.id,
                message.author.id,
                message.content,
                json.dumps([a.url for a in message.attachments]),
                message.created_at.replace(tzinfo=None).isoformat(),
            )
        except Exception as e:
            logger.error(f"Failed to save message {message.id} to DB: {e}")

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.author.bot or not before.guild or before.content == after.content:
            return

        embed = make(
            "📝 Message edited",
            description=(
                f"{before.author.mention} in {before.channel.mention} • "
                f"[Jump to message]({after.jump_url})"
            ),
            color=Color.WARNING,
            user=before.author,
            footer=f"User ID: {before.author.id}",
        )
        embed.add_field(
            name="Before", value=clip(before.content or "*No content*"), inline=False
        )
        embed.add_field(
            name="After", value=clip(after.content or "*No content*"), inline=False
        )

        await send_to_mod_log(self.bot, before.guild, embed)

        if after.id in self.message_cache:
            self.message_cache[after.id]["content"] = after.content

        try:
            await self.bot.database.message_db.update_message_content(
                after.id, after.content
            )
        except Exception as e:
            logger.error(f"Failed to update message {after.id}: {e}")

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        cached = self.message_cache.get(message.id)
        attachments = cached["attachments"] if cached else []
        content = cached["content"] if cached else message.content or "*No content*"

        embed = make(
            "🗑️ Message deleted",
            description=f"{message.author.mention} in {message.channel.mention}",
            color=Color.FAILURE,
            user=message.author,
            footer=f"User ID: {message.author.id}",
        )
        embed.add_field(name="Content", value=clip(content), inline=False)
        if attachments:
            embed.add_field(
                name=f"📎 Attachments ({len(attachments)})",
                value=clip("\n".join(attachments)),
                inline=False,
            )

        await send_to_mod_log(self.bot, message.guild, embed)

        try:
            await self.bot.database.message_db.mark_message_deleted(
                message.id, datetime.utcnow().isoformat()
            )
        except Exception as e:
            logger.error(f"Failed to mark message deleted: {e}")

        self.message_cache.pop(message.id, None)


async def setup(bot):
    await bot.add_cog(MessageLogger(bot))
