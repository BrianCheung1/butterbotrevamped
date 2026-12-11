"""Finding a channel by id: the bot's cache first, then Discord."""

import discord


async def find_channel(bot: discord.Client, channel_id: int):
    """The channel or thread with this id. Raises discord.HTTPException if
    Discord can't give it (deleted: NotFound, no access: Forbidden)."""
    channel = bot.get_channel(channel_id)
    if channel is None:
        channel = await bot.fetch_channel(channel_id)
    return channel
