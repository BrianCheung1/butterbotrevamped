"""The emote request embed and its Approve / Deny buttons; the delete menu."""

import io
from datetime import datetime

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color
from butterbot.core.views import OwnedView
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


# ---------------- /emote delete ----------------

PICKS_PER_PAGE = 25  # the most options a dropdown can hold


async def delete_emoji(
    emoji: discord.Emoji, user: discord.abc.User
) -> tuple[discord.Embed, discord.File | None]:
    """Delete the emoji; the "deleted" embed shows its image, saved first
    because Discord stops serving it once it's gone. Raises HTTPException."""
    try:
        image = await emoji.read()
    except discord.HTTPException:
        image = None
    await emoji.delete(reason=f"Deleted by {user}")
    embed = embeds.success(
        "Emoji deleted",
        description=f"`:{emoji.name}:` was removed by {user.mention}.",
    )
    if image is None:
        return embed, None
    filename = f"{emoji.id}.{'gif' if emoji.animated else 'png'}"
    embed.set_thumbnail(url=f"attachment://{filename}")
    return embed, discord.File(io.BytesIO(image), filename=filename)


def confirm_embed(emoji: discord.Emoji) -> discord.Embed:
    embed = embeds.warning(
        f"Delete :{emoji.name}:?",
        description="This removes it from the server for everyone.",
    )
    embed.set_thumbnail(url=emoji.url)
    return embed


def picker_embed(emojis: list[discord.Emoji], page: int, pages: int) -> discord.Embed:
    return embeds.info(
        "🗑️ Delete an emoji",
        description="Pick the emoji to delete from the menu. You'll see it "
        "before anything is deleted.",
        footer=f"Page {page + 1}/{pages} • {len(emojis)} emojis"
        if pages > 1
        else f"{len(emojis)} emojis",
    )


class DeleteEmojiView(OwnedView):
    """Pick an emoji (the menu shows each one's image), see it, then confirm."""

    remove_on_timeout = True

    def __init__(self, owner_id: int, emojis: list[discord.Emoji]) -> None:
        super().__init__(
            owner_id, hint="Run `/emote delete` to open your own.", timeout=120
        )
        self.owner_id = owner_id
        self.emojis = sorted(emojis, key=lambda e: e.name.lower())
        self.pages = max(1, -(-len(self.emojis) // PICKS_PER_PAGE))
        self.page = 0
        self.chosen: discord.Emoji | None = None
        self.message: discord.Message | None = None
        self._build()

    def embed(self) -> discord.Embed:
        if self.chosen:
            return confirm_embed(self.chosen)
        return picker_embed(self.emojis, self.page, self.pages)

    def _build(self) -> None:
        self.clear_items()
        if self.chosen:
            for label, style, callback in (
                ("Delete", discord.ButtonStyle.danger, self._delete),
                ("Cancel", discord.ButtonStyle.secondary, self._back),
            ):
                button = discord.ui.Button(label=label, style=style)
                button.callback = callback
                self.add_item(button)
            return
        start = self.page * PICKS_PER_PAGE
        pick = discord.ui.Select(
            placeholder="Choose an emoji to delete…",
            options=[
                discord.SelectOption(label=e.name, value=str(e.id), emoji=e)
                for e in self.emojis[start : start + PICKS_PER_PAGE]
            ],
        )
        pick.callback = self._pick
        self.add_item(pick)
        if self.pages > 1:
            for label, step in (("Previous", -1), ("Next", 1)):
                button = discord.ui.Button(
                    label=label,
                    style=discord.ButtonStyle.secondary,
                    disabled=not 0 <= self.page + step < self.pages,
                )
                button.callback = self._turn(step)
                self.add_item(button)

    def _turn(self, step: int):
        async def turn(interaction: discord.Interaction) -> None:
            self.page += step
            self._build()
            await interaction.response.edit_message(embed=self.embed(), view=self)

        return turn

    async def _pick(self, interaction: discord.Interaction) -> None:
        emoji_id = int(interaction.data["values"][0])
        self.chosen = next((e for e in self.emojis if e.id == emoji_id), None)
        self._build()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.chosen = None
        self._build()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    async def _delete(self, interaction: discord.Interaction) -> None:
        # The menu can stay open after someone loses the permission.
        perms = getattr(interaction.user, "guild_permissions", None)
        if not (perms and perms.manage_emojis_and_stickers):
            await interaction.response.send_message(
                embed=embeds.error_embed(
                    "You need the Manage Emojis permission to delete emojis."
                ),
                ephemeral=True,
            )
            return
        emoji = interaction.guild.get_emoji(self.chosen.id) if self.chosen else None
        if emoji is None:
            self.emojis = [
                e for e in self.emojis if e.id != getattr(self.chosen, "id", 0)
            ]
            self.chosen = None
            await interaction.response.send_message(
                embed=embeds.error_embed("That emoji is already gone."), ephemeral=True
            )
            return
        try:
            embed, image = await delete_emoji(emoji, interaction.user)
        except discord.HTTPException as e:
            await interaction.response.send_message(
                embed=embeds.error_embed(f"Couldn't delete it: {e.text or e}"),
                ephemeral=True,
            )
            return
        self.stop()
        await interaction.response.edit_message(
            embed=embed, attachments=[image] if image else [], view=None
        )
