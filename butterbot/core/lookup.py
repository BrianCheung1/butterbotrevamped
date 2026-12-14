"""Finding a channel by id: the cache first, then Discord."""

import discord

# What find_channel raises when Discord can't give a usable channel: an HTTP
# error, or InvalidData (an unknown channel type, or another server's channel).
LOOKUP_ERRORS = (discord.HTTPException, discord.InvalidData)
UNKNOWN_CHANNEL = 10003  # Discord's error code for a deleted channel


async def find_channel(where, channel_id: int):
    """The channel or thread with this id. `where` is the bot, or one server
    (a server's own cache also holds its threads). Raises one of
    LOOKUP_ERRORS if Discord can't give it (deleted: NotFound, no access:
    Forbidden)."""
    cached = getattr(where, "get_channel_or_thread", None) or where.get_channel
    channel = cached(channel_id)
    if channel is None:
        channel = await where.fetch_channel(channel_id)
    return channel


async def find_postable(where, channel_id: int):
    """find_channel, then reopen it if it's an archived thread, so the bot
    can post in it. Raises like find_channel."""
    channel = await find_channel(where, channel_id)
    if isinstance(channel, discord.Thread) and channel.archived:
        await channel.edit(archived=False)
    return channel
