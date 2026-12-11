"""/emote copy (asks moderators first) and /emote delete."""

from datetime import timedelta

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.features.emotes import rules
from butterbot.features.emotes.views import (
    REQUEST_TIMEOUT,
    ApprovalView,
    DeleteEmojiView,
    delete_emoji,
    request_embed,
)

logger = setup_logger("Emotes")
USER_AGENT = (
    "Butterbot Discord bot (+https://github.com/BrianCheung1/butterbotrevamped)"
)


class Emotes(commands.Cog):
    group = app_commands.Group(
        name="emote", description="Copy and remove emotes", guild_only=True
    )

    def __init__(self, bot) -> None:
        self.bot = bot

    async def _download(self, url: str) -> bytes:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(
            timeout=timeout, headers={"User-Agent": USER_AGENT}
        ) as session:
            async with session.get(url) as response:
                if response.status != 200:
                    raise rules.EmoteError("Couldn't download that image.")
                # Read a little past the limit so a huge file fails fast.
                data = await response.content.read(rules.MAX_BYTES * 8)
        return data

    @group.command(
        name="copy",
        description="Request to upload an emoji from an emoji, image URL, or uploaded image.",
    )
    @app_commands.describe(
        emote_or_url="Custom emoji or image URL (.png, .jpg, .gif, .webp)",
        name="Name for the emoji (required for URLs/attachments)",
        attachment="Optional image upload (.png/.jpg/.gif/.webp)",
    )
    async def steal_emote(
        self,
        interaction: discord.Interaction,
        emote_or_url: str | None = None,
        name: str | None = None,
        attachment: discord.Attachment | None = None,
    ) -> None:
        await interaction.response.defer()
        try:
            source = rules.parse(
                emote_or_url,
                name,
                attachment.filename if attachment else None,
                attachment.url if attachment else None,
            )
            image = rules.prepare(source, await self._download(source.url))
        except rules.EmoteError as e:
            await interaction.followup.send(embed=embeds.error_embed(str(e)))
            return
        except (aiohttp.ClientError, TimeoutError, OSError) as e:
            logger.warning(f"Emote download failed: {e}")
            await interaction.followup.send(
                embed=embeds.error_embed("Couldn't download or read that image.")
            )
            return
        expires = utcnow() + timedelta(seconds=REQUEST_TIMEOUT)
        view = ApprovalView(image, source, interaction.user)
        view.message = await interaction.followup.send(
            embed=request_embed(interaction.user, source, expires), view=view, wait=True
        )

    async def emoji_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        return [
            app_commands.Choice(name=f"{emoji.name}", value=str(emoji.id))
            for emoji in interaction.guild.emojis
            if current.lower() in emoji.name.lower()
        ][:25]

    @group.command(
        name="delete",
        description="Delete an emoji from this server.",
        extras={"needs": "Manage Emojis"},  # checked in the command; shown in /help
    )
    @app_commands.describe(
        emote="The emoji to delete (leave empty to pick from a menu with images)"
    )
    @app_commands.autocomplete(emote=emoji_autocomplete)
    async def delete_emote(
        self, interaction: discord.Interaction, emote: str | None = None
    ) -> None:
        if not interaction.user.guild_permissions.manage_emojis_and_stickers:
            await interaction.response.send_message(
                embed=embeds.error_embed("You need Manage Emojis to delete emojis."),
                ephemeral=True,
            )
            return
        if not emote:
            if not interaction.guild.emojis:
                await interaction.response.send_message(
                    embed=embeds.error_embed("This server has no emojis."),
                    ephemeral=True,
                )
                return
            view = DeleteEmojiView(interaction.user.id, list(interaction.guild.emojis))
            await interaction.response.send_message(embed=view.embed(), view=view)
            view.message = await interaction.original_response()
            return
        emoji = None
        if emote.isdigit():
            emoji = discord.utils.get(interaction.guild.emojis, id=int(emote))
        if emoji is None:
            emoji = discord.utils.get(interaction.guild.emojis, name=emote.strip(":"))
        if emoji is None:
            await interaction.response.send_message(
                embed=embeds.error_embed("That emoji isn't in this server."),
                ephemeral=True,
            )
            return
        await interaction.response.defer()  # reading the image takes a moment
        try:
            embed, image = await delete_emoji(emoji, interaction.user)
        except discord.HTTPException as e:
            await interaction.delete_original_response()
            await interaction.followup.send(
                embed=embeds.error_embed(f"Couldn't delete it: {e.text or e}"),
                ephemeral=True,
            )
            return
        if image:
            await interaction.followup.send(embed=embed, file=image)
        else:
            await interaction.followup.send(embed=embed)


async def setup(bot) -> None:
    await bot.add_cog(Emotes(bot))
