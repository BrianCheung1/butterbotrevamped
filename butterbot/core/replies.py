"""Replies only the person who ran the command sees."""

import discord

from butterbot.core.embeds import error_embed

# Pass to every Message.edit that sends no `content`: discord.py applies the
# bot's AllowedMentions.none() only to edits that pass `content`, so without it
# Discord's default (every mention counts) applies and a V2 card's edit pings
# everyone named in it (the lottery's winners).
NO_PINGS = discord.AllowedMentions.none()


async def send_private(interaction: discord.Interaction, embed: discord.Embed) -> None:
    """Send an embed only the user sees, even after a public defer().

    The first follow-up to a command's "thinking..." message replaces it, and
    a public thinking message would make the embed public too, so it's removed
    first. Anything already answered (a result, a panel a button redrew) stays,
    and the embed comes as a private follow-up.
    """
    response = interaction.response
    if not response.is_done():
        await response.send_message(embed=embed, ephemeral=True)
        return
    if response.type is discord.InteractionResponseType.deferred_channel_message:
        try:
            original = await interaction.original_response()
            if original.flags.loading:  # still "thinking...", no answer yet
                await interaction.delete_original_response()
        except discord.HTTPException:
            pass
    await interaction.followup.send(embed=embed, ephemeral=True)


async def refuse(
    interaction: discord.Interaction, message: str, title: str | None = None
) -> None:
    """Tell only the user why something can't be done, and what to do instead."""
    await send_private(interaction, error_embed(message, title))
