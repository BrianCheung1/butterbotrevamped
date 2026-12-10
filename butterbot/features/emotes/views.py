"""The emote request embed and its Approve / Deny buttons."""

from datetime import datetime

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color
from butterbot.features.emotes.rules import Source

REQUEST_TIMEOUT = 86400  # a day for a moderator to answer


def request_embed(
    requester: discord.abc.User, source: Source, expires: datetime
) -> discord.Embed:
    embed = embeds.warning(
        "Emoji request",
        description=(
            f"{requester.mention} wants to add **`:{source.name}:`**.\n"
            f"{embeds.Icon.TIME} Expires {embeds.relative(expires)}"
        ),
        user=requester,
        footer="Moderators with Manage Emojis can approve or deny.",
    )
    embed.set_image(url=source.url)
    return embed


def slots_left(guild: discord.Guild) -> str:
    limit = guild.emoji_limit
    static = sum(not e.animated for e in guild.emojis)
    animated = sum(e.animated for e in guild.emojis)
    return f"Static {limit - static}/{limit} • Animated {limit - animated}/{limit}"


async def _dm(user: discord.abc.User, embed: discord.Embed) -> None:
    try:
        await user.send(embed=embed)
    except discord.HTTPException:
        pass  # DMs closed


class ApprovalView(discord.ui.View):
    def __init__(self, image: bytes, source: Source, requester: discord.abc.User):
        super().__init__(timeout=REQUEST_TIMEOUT)
        self.image = image
        self.source = source
        self.requester = requester
        self.message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.guild_permissions.manage_emojis_and_stickers:
            return True
        await interaction.response.send_message(
            embed=embeds.error_embed("You need Manage Emojis to answer this."),
            ephemeral=True,
        )
        return False

    def _close(self) -> None:
        for child in self.children:
            child.disabled = True
        self.stop()

    @discord.ui.button(label="Approve", emoji="✅", style=discord.ButtonStyle.success)
    async def approve(self, interaction: discord.Interaction, button) -> None:
        self._close()
        name = self.source.name
        try:
            emoji = await interaction.guild.create_custom_emoji(
                name=name,
                image=self.image,
                reason=f"Approved by {interaction.user} for {self.requester}",
            )
        except discord.HTTPException as e:
            embed = embeds.failure(
                "Couldn't add the emoji", description=f"Discord said: {e.text or e}"
            )
            await interaction.response.edit_message(embed=embed, view=None)
            await _dm(
                self.requester,
                embeds.failure(
                    "Emoji not added",
                    description=f"`{name}` was approved but Discord couldn't add it.",
                ),
            )
            return
        embed = embeds.success(
            "Emoji added",
            description=(
                f"{emoji} `:{name}:` requested by {self.requester.mention}, "
                f"approved by {interaction.user.mention}."
            ),
            footer=f"Slots left: {slots_left(interaction.guild)}",
        )
        await interaction.response.edit_message(embed=embed, view=self)
        await _dm(
            self.requester,
            embeds.success("Emoji added", description=f"{emoji} `:{name}:` was added."),
        )

    @discord.ui.button(label="Deny", emoji="❌", style=discord.ButtonStyle.danger)
    async def deny(self, interaction: discord.Interaction, button) -> None:
        self._close()
        embed = embeds.failure(
            "Emoji denied",
            description=(
                f"`:{self.source.name}:` requested by {self.requester.mention} "
                f"was denied by {interaction.user.mention}."
            ),
        )
        await interaction.response.edit_message(embed=embed, view=self)
        await _dm(
            self.requester,
            embeds.failure(
                "Emoji denied",
                description=f"Your emoji `{self.source.name}` was denied.",
            ),
        )

    async def on_timeout(self) -> None:
        if self.message is None:
            return
        for child in self.children:
            child.disabled = True
        try:
            await self.message.edit(
                embed=embeds.make(
                    "⏳ Emoji request expired",
                    description=f"`:{self.source.name}:` got no answer in time.",
                    color=Color.NEUTRAL,
                ),
                view=self,
            )
        except discord.HTTPException:
            pass
        await _dm(
            self.requester,
            embeds.warning(
                "Emoji request expired",
                description=f"Nobody answered your request for `{self.source.name}`.",
            ),
        )
