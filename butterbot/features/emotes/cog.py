"""/emote copy and the Copy emoji message menu (both ask moderators first),
and /emote delete."""

from datetime import timedelta

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.features.emotes import rules
from butterbot.features.emotes.views import (
    REQUEST_TIMEOUT,
    ApprovalView,
    CopyForm,
    DeleteEmojiView,
    EmojiChoice,
    delete_emoji,
)

logger = setup_logger("Emotes")
USER_AGENT = (
    "Butterbot Discord bot (+https://github.com/BrianCheung1/butterbotrevamped)"
)


class Emotes(commands.Cog):
    group = app_commands.Group(
        name="emote", description="Copy and delete server emojis", guild_only=True
    )

    def __init__(self, bot) -> None:
        self.bot = bot
        self.copy_menu = app_commands.ContextMenu(
            name="Copy emoji",
            callback=self.copy_emoji_menu,
            allowed_contexts=app_commands.AppCommandContext(guild=True),
        )

    async def cog_load(self) -> None:
        self.bot.tree.add_command(self.copy_menu)

    async def cog_unload(self) -> None:
        self.bot.tree.remove_command(self.copy_menu.name, type=self.copy_menu.type)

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
        description="Ask to add an emoji: paste one or a link, or upload an image.",
    )
    async def steal_emote(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(CopyForm(self._request))

    async def copy_emoji_menu(
        self, interaction: discord.Interaction, message: discord.Message
    ) -> None:
        """Right-click a message, Apps, Copy emoji: its custom emojis (in the
        text or its reactions), so nobody needs Nitro to paste one."""
        found = rules.emojis_in(
            message.content or "",
            [str(r.emoji) for r in message.reactions if getattr(r.emoji, "id", None)],
        )
        if not found:
            await refuse(
                interaction,
                "That message has no custom emoji. Right-click one with a custom "
                "emoji in its text or reactions, or use `/emote copy`.",
            )
            return
        if len(found) == 1:
            await self._request(interaction, found[0], None, None)
            return
        await EmojiChoice(interaction.user.id, found, self._request).open(
            interaction, ephemeral=True
        )

    async def _request(
        self,
        interaction: discord.Interaction,
        emote_or_url: str | None,
        name: str | None,
        attachment: discord.Attachment | None,
    ) -> None:
        """Download and check the image, then post it for a moderator."""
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
            await refuse(interaction, str(e))
            return
        except (aiohttp.ClientError, TimeoutError, OSError) as e:
            logger.warning(f"Emote download failed: {e}")
            await refuse(interaction, "Couldn't download or read that image.")
            return
        expires = utcnow() + timedelta(seconds=REQUEST_TIMEOUT)
        await ApprovalView(image, source, interaction.user, expires).open(interaction)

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
    @app_commands.describe(emote="The emoji to delete; leave empty to pick from a list")
    @app_commands.autocomplete(emote=emoji_autocomplete)
    async def delete_emote(
        self, interaction: discord.Interaction, emote: str | None = None
    ) -> None:
        if not interaction.user.guild_permissions.manage_emojis_and_stickers:
            await refuse(interaction, "You need Manage Emojis to delete emojis.")
            return
        if not emote:
            if not interaction.guild.emojis:
                await refuse(interaction, "This server has no emojis.")
                return
            view = DeleteEmojiView(interaction.user.id, list(interaction.guild.emojis))
            await view.open(interaction)
            return
        emoji = None
        if emote.isdigit():
            emoji = discord.utils.get(interaction.guild.emojis, id=int(emote))
        if emoji is None:
            emoji = discord.utils.get(interaction.guild.emojis, name=emote.strip(":"))
        if emoji is None:
            await refuse(interaction, "That emoji isn't in this server.")
            return
        await interaction.response.defer()  # reading the image takes a moment
        try:
            embed, image = await delete_emoji(emoji, interaction.user)
        except discord.HTTPException as e:
            await refuse(interaction, f"Couldn't delete it: {e.text or e}")
            return
        if image:
            await interaction.followup.send(embed=embed, file=image)
        else:
            await interaction.followup.send(embed=embed)


async def setup(bot) -> None:
    await bot.add_cog(Emotes(bot))
