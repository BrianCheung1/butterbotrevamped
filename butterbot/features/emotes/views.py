"""The emote request card and its Approve / Deny buttons; the delete panel."""

import io
import urllib.parse
from datetime import datetime

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Color, Icon
from butterbot.core.notice import Notice
from butterbot.core.pagination import page_buttons, page_count
from butterbot.core.replies import refuse
from butterbot.features.emotes.rules import Source

REQUEST_TIMEOUT = 86400  # a day for a moderator to answer
FORM_TIMEOUT = 600  # a closed form never answers: let discord.py forget it
DELETE_TIMEOUT = 300  # /emote delete works from the list it opened with


class CopyForm(discord.ui.Modal):
    """/emote copy: paste an emoji or a link, or upload an image, and
    optionally name it. `on_submit(interaction, text, name, upload)` asks the
    moderators."""

    def __init__(self, on_submit) -> None:
        super().__init__(title="Copy an emoji", timeout=FORM_TIMEOUT)
        self.submit = on_submit
        self.source = discord.ui.TextInput(
            placeholder="Paste an emoji or https://.../image.png",
            required=False,
            max_length=400,
        )
        self.upload = discord.ui.FileUpload(required=False, max_values=1)
        self.name = discord.ui.TextInput(
            placeholder="pog", required=False, min_length=2, max_length=32
        )
        self.add_item(
            discord.ui.Label(
                text="Emoji or image link",
                description="No Nitro? Right-click an emoji in chat → Copy Link, "
                "and paste it here",
                component=self.source,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Or upload an image",
                description=".png, .jpg, .gif or .webp, under 256 KB",
                component=self.upload,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Name",
                description="Letters, numbers and _; leave empty to keep its own name",
                component=self.name,
            )
        )
        self.add_item(
            discord.ui.TextDisplay(
                "-# Tip: right-click a message with the emoji → Apps → **Copy emoji**"
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        upload = self.upload.values[0] if self.upload.values else None
        await self.submit(
            interaction,
            self.source.value.strip() or None,
            self.name.value.strip() or None,
            upload,
        )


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


class EmojiChoice(layout.OwnedLayout):
    """Copy emoji on a message with several custom emojis: pick one to ask
    the moderators for."""

    def __init__(self, owner_id: int, emojis: list[str], request) -> None:
        super().__init__(owner_id, hint="Right-click a message to copy your own.")
        self.emojis, self.request = emojis, request
        self.done = ""

    def draw(self) -> None:
        items: list[discord.ui.Item] = [layout.heading("😀 Copy which emoji?")]
        if self.done:
            items.append(layout.text(self.done))
        else:
            items.append(layout.text(" ".join(self.emojis)))
            menu = discord.ui.Select(
                placeholder="Pick an emoji",
                options=[
                    discord.SelectOption(
                        label=_emoji_name(e),
                        value=e,
                        emoji=discord.PartialEmoji.from_str(e),
                    )
                    for e in self.emojis
                ],
            )
            menu.callback = self._picked
            items.append(layout.row(menu))
        self.add_item(layout.card(*items))

    async def _picked(self, interaction: discord.Interaction) -> None:
        chosen = interaction.data["values"][0]
        self.done = f"Asked the moderators for {chosen}."
        self.stop()
        await self.request(interaction, chosen, None, None)  # answers the click
        await self.show(interaction)


def _emoji_name(text: str) -> str:
    return text.strip("<>").split(":")[1]


class ApprovalView(layout.OwnedLayout):
    """An emoji request: any moderator with Manage Emojis approves or denies
    it within a day; the card then shows the answer and the requester gets a
    DM."""

    def __init__(
        self,
        image: bytes,
        source: Source,
        requester: discord.abc.User,
        expires: datetime,
    ) -> None:
        super().__init__(None, timeout=REQUEST_TIMEOUT)
        self.image, self.source = image, source
        self.requester, self.expires = requester, expires
        # (heading, text, colour, footnote) once answered or expired
        self.result: tuple[str, str, discord.Color, str | None] | None = None

    async def _may_answer(self, interaction: discord.Interaction) -> bool:
        """Not one owner: anyone with Manage Emojis may answer, once (two
        moderators clicking together must not add it twice)."""
        if not interaction.user.guild_permissions.manage_emojis_and_stickers:
            await refuse(interaction, "You need Manage Emojis to answer this.")
            return False
        if self.is_finished():
            await refuse(interaction, "Another moderator already answered this.")
            return False
        return True

    def draw(self) -> None:
        name = self.source.name
        if self.result is None:
            items = [
                layout.heading(f"{Icon.WARNING} Emoji request"),
                layout.text(
                    f"{self.requester.mention} wants to add **`:{name}:`**.\n"
                    f"{Icon.TIME} Expires {embeds.relative(self.expires)}"
                ),
                discord.ui.MediaGallery(discord.MediaGalleryItem(self.source.url)),
                layout.small("Moderators with Manage Emojis can approve or deny."),
            ]
            color = Color.WARNING
        else:
            heading, body, color, footnote = self.result
            items = [layout.heading(heading), layout.text(body)]
            if footnote:
                items.append(layout.small(footnote))
        self.add_item(layout.card(*items, color=color))
        waiting = self.result is None
        self.add_item(
            layout.row(
                layout.button(
                    "Approve",
                    self._approve if waiting else None,
                    emoji="✅",
                    style=discord.ButtonStyle.success,
                ),
                layout.button(
                    "Deny",
                    self._deny if waiting else None,
                    emoji="❌",
                    style=discord.ButtonStyle.danger,
                ),
            )
        )

    async def _approve(self, interaction: discord.Interaction) -> None:
        if not await self._may_answer(interaction):
            return
        self.stop()
        name = self.source.name
        try:
            emoji = await interaction.guild.create_custom_emoji(
                name=name,
                image=self.image,
                reason=f"Approved by {interaction.user} for {self.requester}",
            )
        except discord.HTTPException as e:
            self.result = (
                f"{Icon.FAILURE} Couldn't add the emoji",
                f"Discord said: {e.text or e}",
                Color.FAILURE,
                None,
            )
            await self.show(interaction)
            await _dm(
                self.requester,
                embeds.failure(
                    "Emoji not added",
                    description=f"`{name}` was approved but Discord couldn't add it.",
                ),
            )
            return
        self.result = (
            f"{Icon.SUCCESS} Emoji added",
            f"{emoji} `:{name}:` requested by {self.requester.mention}, "
            f"approved by {interaction.user.mention}.",
            Color.SUCCESS,
            f"Slots left: {slots_left(interaction.guild)}",
        )
        await self.show(interaction)
        await _dm(
            self.requester,
            embeds.success("Emoji added", description=f"{emoji} `:{name}:` was added."),
        )

    async def _deny(self, interaction: discord.Interaction) -> None:
        if not await self._may_answer(interaction):
            return
        self.stop()
        self.result = (
            f"{Icon.FAILURE} Emoji denied",
            f"`:{self.source.name}:` requested by {self.requester.mention} "
            f"was denied by {interaction.user.mention}.",
            Color.FAILURE,
            None,
        )
        await self.show(interaction)
        await _dm(
            self.requester,
            embeds.failure(
                "Emoji denied",
                description=f"Your emoji `{self.source.name}` was denied.",
            ),
        )

    async def on_timeout(self) -> None:
        self.result = (
            "⏳ Emoji request expired",
            f"`:{self.source.name}:` got no answer in time.",
            Color.NEUTRAL,
            None,
        )
        self.redraw()
        await self.close()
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


LIST_COLUMNS = 3  # emojis per line in the picker's list


def emoji_list(emojis: list[discord.Emoji]) -> str:
    """Each emoji's image and name, a few to a line."""
    cells = [f"{e} `{e.name}`" for e in emojis]
    return "\n".join(
        "  ".join(cells[i : i + LIST_COLUMNS])
        for i in range(0, len(cells), LIST_COLUMNS)
    )


def deleted_names(deleted: list[str]) -> str:
    return embeds.clip(", ".join(f"`:{n}:`" for n in deleted), 1000)


class DeleteEmojiView(layout.OwnedLayout):
    """Pick an emoji (the list and the menu show each one's image), see it,
    confirm, then come back to the list to delete another. On a timer, like
    /shop: it deletes from a list read when it opened."""

    def __init__(self, owner_id: int, emojis: list[discord.Emoji]) -> None:
        super().__init__(
            owner_id,
            hint="Run `/emote delete` to open your own.",
            timeout=DELETE_TIMEOUT,
        )
        self.emojis = sorted(emojis, key=lambda e: e.name.lower())
        self.page = 0
        self.chosen: discord.Emoji | None = None
        self.deleted: list[str] = []
        self.notice: Notice | None = None
        self.picture: str | None = None  # the last deleted emoji's attachment
        self.done = False

    @property
    def pages(self) -> int:
        return page_count(len(self.emojis), PICKS_PER_PAGE)

    # ---------------- Screens ----------------

    def draw(self) -> None:
        if self.done:
            self._draw_finished()
        elif self.chosen:
            self._draw_confirm()
        else:
            self._draw_list()

    def _notice_item(self) -> discord.ui.Item:
        if self.picture:  # the emoji is gone from Discord: its saved image
            return layout.section(
                self.notice.text,
                layout.picture(f"attachment://{self.picture}", "The deleted emoji"),
            )
        return layout.text(self.notice.text)

    def _draw_list(self) -> None:
        start = self.page * PICKS_PER_PAGE
        shown = self.emojis[start : start + PICKS_PER_PAGE]
        menu = discord.ui.Select(
            placeholder="Choose an emoji to delete…",
            options=[
                discord.SelectOption(label=e.name, value=str(e.id), emoji=e)
                for e in shown
            ],
        )
        menu.callback = self._pick
        items = [layout.heading("🗑️ Delete an emoji")]
        if self.notice:
            items.append(self._notice_item())
        items += [
            layout.text(
                "Pick the emoji to delete from the menu. You'll see it before "
                "anything is deleted."
            ),
            layout.text(embeds.clip(emoji_list(shown), 2000)),
            # The menu picks what the card shows: inside it.
            layout.row(menu),
        ]
        if self.deleted:
            items.append(
                layout.text(
                    f"**Deleted ({len(self.deleted)})**\n" + deleted_names(self.deleted)
                )
            )
        count = embeds.plural(len(self.emojis), "emoji")
        page = f"Page {self.page + 1}/{self.pages} • " if self.pages > 1 else ""
        items.append(layout.small(page + count))
        self.add_item(layout.card(*items))
        buttons = []
        if self.pages > 1:
            buttons += page_buttons(self.page, self.pages, self._turn)
        buttons.append(layout.button("Done", self._done))
        self.add_item(layout.row(*buttons))

    def _draw_confirm(self) -> None:
        emoji = self.chosen
        self.add_item(
            layout.card(
                layout.section(
                    f"## Delete :{emoji.name}:?\n"
                    "This removes it from the server for everyone.",
                    layout.picture(emoji.url, f"The :{emoji.name}: emoji"),
                ),
                color=Color.WARNING,
            )
        )
        self.add_item(
            layout.row(
                layout.button("Delete", self._delete, style=discord.ButtonStyle.danger),
                layout.button("Cancel", self._back),
            )
        )

    def _draw_finished(self) -> None:
        if not self.deleted:
            items = [
                layout.heading("🗑️ Delete an emoji"),
                layout.text("Nothing was deleted."),
            ]
            color = Color.INFO
        else:
            items = [
                layout.heading(
                    f"{Icon.SUCCESS} Deleted {embeds.plural(len(self.deleted), 'emoji')}"
                ),
                layout.text(deleted_names(self.deleted)),
            ]
            color = Color.SUCCESS
        if self.picture:  # the last one deleted: its image was attached
            items.append(self._notice_item())
        self.add_item(layout.card(*items, color=color))

    # ---------------- Moving around ----------------

    async def _redraw(
        self, interaction: discord.Interaction, image: discord.File | None = None
    ) -> None:
        """Show the panel; the attachment is the last deleted emoji's image
        (or nothing, which clears the previous one)."""
        self.picture = image.filename if image else None
        await self.show(interaction, attachments=[image] if image else [])

    async def _turn(self, interaction: discord.Interaction, page: int) -> None:
        self.page, self.notice = page, None
        await self._redraw(interaction)

    async def _pick(self, interaction: discord.Interaction) -> None:
        emoji_id = int(interaction.data["values"][0])
        self.chosen = next((e for e in self.emojis if e.id == emoji_id), None)
        await self._redraw(interaction)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.chosen, self.notice = None, None
        await self._redraw(interaction)

    async def _done(self, interaction: discord.Interaction) -> None:
        self.done = True
        self.stop()
        await self._redraw(interaction)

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
            self.notice = Notice.failure(f"`:{name}:` is already gone.")
        else:
            try:
                _, image = await delete_emoji(emoji, interaction.user)
            except discord.HTTPException as e:
                await refuse(interaction, f"Couldn't delete it: {e.text or e}")
                return
            self.deleted.append(emoji.name)
            self.notice = Notice.success(f"Deleted `:{emoji.name}:`.")
        self._forget(chosen_id)
        if not self.emojis:
            self.done = True  # nothing left to pick
            self.stop()
        await self._redraw(interaction, image)
