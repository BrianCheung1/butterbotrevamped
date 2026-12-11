"""Replies only the person who ran the command sees."""

import discord


async def send_private(interaction: discord.Interaction, embed: discord.Embed) -> None:
    """Send an embed only the user sees, even after a public defer().

    A follow-up after a public "thinking..." message is public too, so the
    thinking message is removed first and the embed sent as a new private one.
    """
    if not interaction.response.is_done():
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return
    try:
        await interaction.delete_original_response()
    except discord.HTTPException:
        pass
    await interaction.followup.send(embed=embed, ephemeral=True)
