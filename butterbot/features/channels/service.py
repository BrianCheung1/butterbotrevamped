"""Posting to the channels servers have chosen: broadcasts and the mod log."""

import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import discord

from butterbot.core.logger import setup_logger
from butterbot.core.lookup import LOOKUP_ERRORS, UNKNOWN_CHANNEL, find_postable
from butterbot.features.channels import rules
from butterbot.features.channels.repository import GuildSettingsRepository

logger = setup_logger("Channels")


# what a mod log entry is: an embed, or one with a view of link buttons
ModLogPost = discord.Embed | tuple[discord.Embed, discord.ui.View]


@dataclass
class BroadcastStats:
    sent: int = 0
    no_channel: int = 0
    turned_off: int = 0  # the server turned this event off
    not_found: int = 0
    forbidden: int = 0
    failed: int = 0


class ChannelService:
    def __init__(self, repo: GuildSettingsRepository) -> None:
        self.repo = repo
        # Mod log channels Discord said were deleted (ids are never reused),
        # so a server whose mod log is gone doesn't cost a call per event.
        # Connecting a channel again (connect) takes its id out.
        self.gone: set[int] = set()

    async def panel_settings(
        self, guild_id: int
    ) -> tuple[dict[str, int | None], dict[str, frozenset[str]]]:
        """The server's channels, and the events each type with events posts."""
        settings, saved = await self.repo.panel(guild_id)
        events = {
            key: rules.parse_events(text, rules.channel_type(key).events)
            for key, text in saved.items()
        }
        return settings, events

    async def connect(self, guild_id: int, key: str, channel_id: int) -> None:
        await self.repo.set(guild_id, key, channel_id)
        self.gone.discard(channel_id)  # it's there now
        logger.info(f"Set {key} to {channel_id} in {guild_id}")

    async def disconnect(self, guild_id: int, key: str) -> None:
        await self.repo.remove(guild_id, key)
        logger.info(f"Removed {key} in {guild_id}")

    async def set_events(self, guild_id: int, key: str, chosen: frozenset[str]) -> None:
        options = rules.channel_type(key).events
        await self.repo.set_events(guild_id, key, rules.format_events(chosen, options))
        logger.info(f"Set {key} events to {sorted(chosen)} in {guild_id}")

    async def wants(self, guild_id: int, key: str, event: str) -> bool:
        """True if the server posts `event` in its `key` channel (the type's
        events left unchosen mean all of them)."""
        options = rules.channel_type(key).events
        return event in rules.parse_events(
            await self.repo.events(guild_id, key), options
        )

    async def broadcast(
        self,
        bot: discord.Client,
        key: str,
        post: discord.Embed | discord.ui.LayoutView,
        view: discord.ui.View | None = None,
        event: str | None = None,
    ) -> BroadcastStats:
        """Send the post to the chosen channel of every server that set one:
        a V2 card (core.layout's Post or Still), or an embed with an optional
        `view`. Either goes on every post, so it may only hold lasting items
        (core.pagination): a stateful view can't be shared. With an `event`,
        servers that turned that event off are skipped."""
        send = (
            {"view": post}
            if isinstance(post, discord.ui.LayoutView)
            else {"embed": post, "view": view}
        )
        stats = BroadcastStats()
        for guild in bot.guilds:
            channel_id = await self.repo.get(guild.id, key)
            if not channel_id:
                stats.no_channel += 1
                continue
            if event is not None and not await self.wants(guild.id, key, event):
                stats.turned_off += 1
                continue
            try:
                channel = await find_postable(bot, channel_id)
                await channel.send(**send)
                stats.sent += 1
            except discord.NotFound:
                logger.warning(f"{key} channel {channel_id} is gone in {guild.id}")
                stats.not_found += 1
            except discord.Forbidden:
                logger.warning(f"No permission for {key} in {guild.id}")
                stats.forbidden += 1
            except LOOKUP_ERRORS as e:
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
                found.append(await find_postable(bot, channel_id))
            except LOOKUP_ERRORS:
                missing.append(channel_id)
        return found, missing

    async def mod_log(
        self,
        guild: discord.Guild | None,
        event: str,
        build: Callable[[], ModLogPost | Awaitable[ModLogPost]],
    ) -> bool:
        """Post `build()`'s embed to the server's mod log, if it has one that
        posts `event` (a rules event key). `build` runs only then, so slow work
        in it (reading the audit log) is skipped for events that are off. It
        may return (embed, view) for link buttons under the embed."""
        if guild is None:
            return False
        channel_id, saved = await self.repo.mod_log(guild.id)
        if channel_id is None or channel_id in self.gone:
            return False
        if event not in rules.parse_events(saved):
            return False
        post = build()
        if inspect.isawaitable(post):
            post = await post
        embed, view = post if isinstance(post, tuple) else (post, None)
        try:
            channel = await find_postable(guild, channel_id)
            await channel.send(embed=embed, **({"view": view} if view else {}))
            return True
        except discord.NotFound as e:
            if e.code == UNKNOWN_CHANNEL:  # deleted, not just hidden for now
                logger.warning(f"The mod log channel in {guild.id} was deleted")
                self.gone.add(channel_id)
            else:
                logger.warning(f"Couldn't post to the mod log in {guild.id}: {e}")
            return False
        except LOOKUP_ERRORS as e:
            logger.warning(f"Couldn't post to the mod log in {guild.id}: {e}")
            return False
