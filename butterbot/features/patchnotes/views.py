"""The owner's draft DM (Post / Edit / Skip) and the public patch note history.

The draft buttons are DynamicItems: their custom_id carries the draft id, so
they keep working after the bot restarts.
"""

import discord

from butterbot.core import embeds
from butterbot.core.checks import is_owner_check
from butterbot.core.logger import setup_logger
from butterbot.features.patchnotes import rules
from butterbot.features.patchnotes.repository import (
    Draft,
    DraftClosed,
    Note,
    PatchNoteRepository,
)

logger = setup_logger("PatchNotes")
CLOSED = "This draft was already posted or skipped."


def note_embed(
    note: Note, page: int | None = None, total: int | None = None
) -> discord.Embed:
    embed = embeds.info(
        f"🛠️ Patch #{note.number}",
        description=rules.as_bullets(rules.stored(note.changes)),
    )
    embed.timestamp = note.created
    footer = f"By {note.author_name}"
    if page and total:
        footer += f" • Page {page}/{total}"
    embed.set_footer(text=footer)
    if note.image_url:
        embed.set_image(url=note.image_url)
    return embed


def announcement_embed(note: Note) -> discord.Embed:
    embed = embeds.make(
        f"🛠️ Patch Notes #{note.number}",
        description=rules.as_bullets(rules.stored(note.changes)),
        color=embeds.Color.SUCCESS,
    )
    embed.set_footer(text=f"By {note.author_name}")
    return embed


def draft_embed(draft: Draft) -> discord.Embed:
    """Just the changes, as players will see them."""
    embed = embeds.make(
        "📝 Patch notes draft",
        description=rules.as_bullets(draft.lines) or "(empty)",
        color=embeds.Color.WARNING,
    )
    embed.set_footer(text="Post sends it to every server's Patch Notes channel.")
    return embed


def draft_view(draft_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(PostDraft(draft_id))
    view.add_item(EditDraft(draft_id))
    view.add_item(SkipDraft(draft_id))
    return view


def _repo(interaction: discord.Interaction) -> PatchNoteRepository:
    return interaction.client.patchnotes.repo


def _closed(
    interaction: discord.Interaction, status: str, posted: bool = False
) -> discord.Embed:
    """The draft's own embed, marked posted or skipped."""
    found = interaction.message.embeds if interaction.message else []
    embed = found[0] if found else embeds.info("Patch notes draft")
    embed.color = embeds.Color.SUCCESS if posted else embeds.Color.NEUTRAL
    embed.set_footer(text=status)
    return embed


async def _owner_only(interaction: discord.Interaction) -> bool:
    if is_owner_check(interaction):
        return True
    await interaction.response.send_message(
        embed=embeds.error_embed("Only the bot owner can do that."), ephemeral=True
    )
    return False


class PostDraft(
    discord.ui.DynamicItem[discord.ui.Button], template=r"patchdraft:post:(?P<id>\d+)"
):
    def __init__(self, draft_id: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Post",
                style=discord.ButtonStyle.green,
                custom_id=f"patchdraft:post:{draft_id}",
            )
        )
        self.draft_id = draft_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        if not await _owner_only(interaction):
            return
        try:
            note = await _repo(interaction).post_draft(
                self.draft_id, interaction.user.id, interaction.user.name
            )
        except DraftClosed:
            await interaction.response.send_message(
                embed=embeds.error_embed(CLOSED), ephemeral=True
            )
            return
        await interaction.response.edit_message(
            embed=_closed(interaction, f"✅ Posted as Patch #{note.number}", True),
            view=None,
        )
        stats = await interaction.client.channels.broadcast(
            interaction.client, "patchnotes_channel_id", announcement_embed(note)
        )
        await interaction.followup.send(
            embed=embeds.success(
                f"Patch #{note.number} posted",
                description=f"Sent to {stats.sent} server(s).",
            ),
            ephemeral=True,
        )


class SkipDraft(
    discord.ui.DynamicItem[discord.ui.Button], template=r"patchdraft:skip:(?P<id>\d+)"
):
    def __init__(self, draft_id: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Skip",
                style=discord.ButtonStyle.gray,
                custom_id=f"patchdraft:skip:{draft_id}",
            )
        )
        self.draft_id = draft_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        if not await _owner_only(interaction):
            return
        try:
            await _repo(interaction).skip_draft(self.draft_id)
        except DraftClosed:
            await interaction.response.send_message(
                embed=embeds.error_embed(CLOSED), ephemeral=True
            )
            return
        await interaction.response.edit_message(
            embed=_closed(interaction, "⏭️ Skipped: these PRs won't be announced"),
            view=None,
        )


class EditDraft(
    discord.ui.DynamicItem[discord.ui.Button], template=r"patchdraft:edit:(?P<id>\d+)"
):
    def __init__(self, draft_id: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Edit",
                style=discord.ButtonStyle.blurple,
                custom_id=f"patchdraft:edit:{draft_id}",
            )
        )
        self.draft_id = draft_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        if not await _owner_only(interaction):
            return
        draft = await _repo(interaction).draft(self.draft_id)
        if draft is None or draft.status != "pending":
            await interaction.response.send_message(
                embed=embeds.error_embed(CLOSED), ephemeral=True
            )
            return
        await interaction.response.send_modal(EditDraftModal(draft))


class EditDraftModal(discord.ui.Modal, title="Edit patch notes"):
    def __init__(self, draft: Draft) -> None:
        super().__init__()
        self.draft = draft
        self.text = discord.ui.TextInput(
            label="One change per line",
            style=discord.TextStyle.paragraph,
            default="\n".join(draft.lines)[: rules.MAX_TEXT],
            max_length=rules.MAX_TEXT,
        )
        self.add_item(self.text)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        lines = rules.parse_text(self.text.value)
        if not lines:
            await interaction.response.send_message(
                embed=embeds.error_embed("A patch note needs at least one line."),
                ephemeral=True,
            )
            return
        try:
            draft = await _repo(interaction).update_draft(self.draft.id, lines)
        except DraftClosed:
            await interaction.response.send_message(
                embed=embeds.error_embed(CLOSED), ephemeral=True
            )
            return
        await interaction.response.edit_message(
            embed=draft_embed(draft), view=draft_view(draft.id)
        )


class HistoryView(discord.ui.View):
    """Pages through saved patch notes, newest first."""

    def __init__(self, notes: list[Note], owner: discord.abc.User) -> None:
        super().__init__(timeout=60)
        self.notes = list(reversed(notes))
        self.owner = owner
        self.page = 0
        self.message: discord.Message | None = None
        self._update()

    def embed(self) -> discord.Embed:
        return note_embed(
            self.notes[self.page], page=self.page + 1, total=len(self.notes)
        )

    def _update(self) -> None:
        self.prev_button.disabled = self.page == 0
        self.next_button.disabled = self.page >= len(self.notes) - 1

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner.id:
            await interaction.response.send_message(
                embed=embeds.error_embed(
                    "These buttons aren't yours. Run `/patchnote view` yourself."
                ),
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="⬅ Previous", style=discord.ButtonStyle.gray)
    async def prev_button(self, interaction: discord.Interaction, button) -> None:
        self.page = max(self.page - 1, 0)
        self._update()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    @discord.ui.button(label="➡ Next", style=discord.ButtonStyle.gray)
    async def next_button(self, interaction: discord.Interaction, button) -> None:
        self.page = min(self.page + 1, len(self.notes) - 1)
        self._update()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass
