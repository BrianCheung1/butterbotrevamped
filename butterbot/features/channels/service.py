"""Posting to the channels servers have chosen: broadcasts and the mod log."""

from collections.abc import Callable
from dataclasses import dataclass

import discord

from butterbot.core.logger import setup_logger
from butterbot.core.lookup import find_channel
from butterbot.features.channels.repository import GuildSettingsRepository

logger = setup_logger("Channels")


@dataclass
class BroadcastStats:
    sent: int = 0
    no_channel: int = 0
    not_found: int = 0
    forbidden: int = 0
    failed: int = 0


class ChannelService:
    def __init__(self, repo: GuildSettingsRepository) -> None:
        self.repo = repo

    async def broadcast(
        self,
        bot: discord.Client,
        key: str,
        embed: discord.Embed,
        view: discord.ui.View | Callable[[], discord.ui.View] | None = None,
    ) -> BroadcastStats:
        """Send the embed to the chosen channel of every server that set one.

        Pass a function as `view` to give each server its own view (buttons
        that keep state, such as pages, must not be shared between messages)."""
        stats = BroadcastStats()
        for guild in bot.guilds:
            channel_id = await self.repo.get(guild.id, key)
            if not channel_id:
                stats.no_channel += 1
                continue
            try:
                channel = await find_channel(bot, channel_id)
                if isinstance(channel, discord.Thread) and channel.archived:
                    await channel.edit(archived=False)
                own = view() if callable(view) else view
                message = await channel.send(embed=embed, view=own)
                if own is not None and hasattr(own, "message"):
                    own.message = message
                stats.sent += 1
            except discord.NotFound:
                logger.warning(f"{key} channel {channel_id} is gone in {guild.id}")
                stats.not_found += 1
            except discord.Forbidden:
                logger.warning(f"No permission for {key} in {guild.id}")
                stats.forbidden += 1
            except discord.HTTPException as e:
                logger.error(f"Couldn't post {key} in {guild.id}: {e}")
                stats.failed += 1
        logger.info(f"Broadcast {key}: {stats}")
        return stats

    async def channels_for(
        self, bot: discord.Client, key: str, fallback: str | None = None
    ) -> tuple[list, list[int]]:
        """Every server's channel for `key` (or `fallback` where `key` isn't
        set): (the channels found, the ids Discord couldn't give). Logs
        nothing, so the error log can use it without logging about itself."""
        found, missing = [], []
        for channel_id in await self.repo.everywhere(key, fallback):
            try:
                found.append(await find_channel(bot, channel_id))
            except discord.HTTPException:
                missing.append(channel_id)
        return found, missing

    async def mod_log(self, guild: discord.Guild | None, embed: discord.Embed) -> bool:
        """Post to the server's mod log channel, if it has one."""
        if guild is None:
            return False
        channel_id = await self.repo.get(guild.id, "mod_log_channel_id")
        channel = guild.get_channel(channel_id) if channel_id else None
        if channel is None:
            return False
        try:
            await channel.send(embed=embed)
            return True
        except discord.HTTPException as e:
            logger.warning(f"Couldn't post to the mod log in {guild.id}: {e}")
            return False
