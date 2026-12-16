"""The emote request embed and its Approve / Deny buttons; the delete menu."""

import io
import urllib.parse
from datetime import datetime

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color
from butterbot.core.pagination import page_buttons
from butterbot.core.replies import refuse
from butterbot.core.views import UNTIL_RESTART, OwnedView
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
        await refuse(interaction, "You need Manage Emojis to answer this.")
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
    # Named after emoji.url, which read() fetched, so the extension matches the bytes.
    filename = urllib.parse.urlparse(emoji.url).path.rsplit("/", 1)[-1]
    embed.set_thumbnail(url=f"attachment://{filename}")
    return embed, discord.File(io.BytesIO(image), filename=filename)


def confirm_embed(emoji: discord.Emoji) -> discord.Embed:
    embed = embeds.warning(
        f"Delete :{emoji.name}:?",
        description="This removes it from the server for everyone.",
    )
    embed.set_thumbnail(url=emoji.url)
    return embed


LIST_COLUMNS = 3  # emojis per line in the picker's list


def emoji_list(emojis: list[discord.Emoji]) -> str:
    """Each emoji's image and name, a few to a line."""
    cells = [f"{e} `{e.name}`" for e in emojis]
    return "\n".join(
        "  ".join(cells[i : i + LIST_COLUMNS])
        for i in range(0, len(cells), LIST_COLUMNS)
    )


def picker_embed(
    emojis: list[discord.Emoji],
    page: int,
    pages: int,
    notice: str | None = None,
    deleted: list[str] | None = None,
) -> discord.Embed:
    start = page * PICKS_PER_PAGE
    lines = [notice, ""] if notice else []
    lines += [
        "Pick the emoji to delete from the menu. You'll see it before anything "
        "is deleted.",
        "",
        emoji_list(emojis[start : start + PICKS_PER_PAGE]),
    ]
    embed = embeds.info(
        "🗑️ Delete an emoji",
        description=embeds.clip("\n".join(lines), 4096),
        footer=f"Page {page + 1}/{pages} • {len(emojis)} emojis"
        if pages > 1
        else f"{len(emojis)} emojis",
    )
    if deleted:
        embed.add_field(
            name=f"Deleted ({len(deleted)})",
            value=embeds.clip(", ".join(f"`:{n}:`" for n in deleted)),
            inline=False,
        )
    return embed


def finished_embed(deleted: list[str]) -> discord.Embed:
    if not deleted:
        return embeds.info("🗑️ Delete an emoji", description="Nothing was deleted.")
    return embeds.success(
        f"Deleted {len(deleted)} emoji{'s' if len(deleted) != 1 else ''}",
        description=embeds.clip(", ".join(f"`:{n}:`" for n in deleted), 4096),
    )


class DeleteEmojiView(OwnedView):
    """Pick an emoji (the list and the menu show each one's image), see it,
    confirm, then come back to the list to delete another."""

    remove_on_timeout = True

    def __init__(self, owner_id: int, emojis: list[discord.Emoji]) -> None:
        super().__init__(
            owner_id,
            hint="Run `/emote delete` to open your own.",
            timeout=UNTIL_RESTART,
        )
        self.owner_id = owner_id
        self.emojis = sorted(emojis, key=lambda e: e.name.lower())
        self.page = 0
        self.chosen: discord.Emoji | None = None
        self.deleted: list[str] = []
        self.notice: str | None = None
        self.message: discord.Message | None = None
        self._build()

    @property
    def pages(self) -> int:
        return max(1, -(-len(self.emojis) // PICKS_PER_PAGE))

    def embed(self) -> discord.Embed:
        if self.chosen:
            return confirm_embed(self.chosen)
        return picker_embed(
            self.emojis, self.page, self.pages, self.notice, self.deleted
        )

    def _build(self) -> None:
        self.clear_items()
        if self.chosen:
            buttons = (
                ("Delete", discord.ButtonStyle.danger, self._delete),
                ("Cancel", discord.ButtonStyle.secondary, self._back),
            )
        else:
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
                for button in page_buttons(self.page, self.pages, self._turn):
                    self.add_item(button)
            buttons = (("Done", discord.ButtonStyle.secondary, self._done),)
        for label, style, callback in buttons:
            button = discord.ui.Button(label=label, style=style)
            button.callback = callback
            self.add_item(button)

    async def _show(
        self, interaction: discord.Interaction, image: discord.File | None = None
    ) -> None:
        """Redraw the panel; the attachment is the last deleted emoji's image
        (or nothing, which clears the previous one)."""
        self._build()
        embed = self.embed()
        if image:
            embed.set_thumbnail(url=f"attachment://{image.filename}")
        await interaction.response.edit_message(
            embed=embed, attachments=[image] if image else [], view=self
        )

    async def _turn(self, interaction: discord.Interaction, page: int) -> None:
        self.page, self.notice = page, None
        await self._show(interaction)

    async def _pick(self, interaction: discord.Interaction) -> None:
        emoji_id = int(interaction.data["values"][0])
        self.chosen = next((e for e in self.emojis if e.id == emoji_id), None)
        await self._show(interaction)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.chosen, self.notice = None, None
        await self._show(interaction)

    async def _done(self, interaction: discord.Interaction) -> None:
        self.stop()
        await interaction.response.edit_message(
            embed=finished_embed(self.deleted), attachments=[], view=None
        )

    def _forget(self, emoji_id: int) -> None:
        """Drop an emoji from the list and go back to it, on a page that exists."""
        self.emojis = [e for e in self.emojis if e.id != emoji_id]
        self.chosen = None
        self.page = min(self.page, self.pages - 1)

    async def _delete(self, interaction: discord.Interaction) -> None:
        # The menu can stay open after someone loses the permission.
        perms = getattr(interaction.user, "guild_permissions", None)
        if not (perms and perms.manage_emojis_and_stickers):
            await refuse(
                interaction, "You need the Manage Emojis permission to delete emojis."
            )
            return
        chosen_id = getattr(self.chosen, "id", 0)
        emoji = interaction.guild.get_emoji(chosen_id) if self.chosen else None
        image = None
        if emoji is None:
            name = getattr(self.chosen, "name", "?")
            self.notice = f"{embeds.Icon.FAILURE} `:{name}:` is already gone."
        else:
            try:
                _, image = await delete_emoji(emoji, interaction.user)
            except discord.HTTPException as e:
                await refuse(interaction, f"Couldn't delete it: {e.text or e}")
                return
            self.deleted.append(emoji.name)
            self.notice = f"{embeds.Icon.SUCCESS} Deleted `:{emoji.name}:`."
        self._forget(chosen_id)
        if self.emojis:
            await self._show(interaction, image)
            return
        self.stop()  # nothing left to pick
        embed = finished_embed(self.deleted)
        if image:
            embed.set_thumbnail(url=f"attachment://{image.filename}")
        await interaction.response.edit_message(
            embed=embed, attachments=[image] if image else [], view=None
        )
