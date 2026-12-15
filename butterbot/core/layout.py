"""Components V2 screens in the bot's style (decision 0005).

A V2 message is built from text blocks inside a coloured card instead of an
embed. Features never subclass `discord.ui.LayoutView` themselves: they use
`OwnedLayout` (one person's screen, like `views.OwnedView`) and build its card
with `card`, `heading`, `small` and `divider`.

A V2 message can't carry an embed or content, and Discord can't turn it back
into an embed message: `show` clears both whenever it puts a layout on a
message, so a screen that started as an embed can switch to a layout.
"""

import discord

from butterbot.core.embeds import Color
from butterbot.core.replies import refuse

MAX_TEXT = 4000  # Discord's limit for all text on one V2 message
MAX_ITEMS = 40  # ...and for its components, nested ones included


def heading(text: str) -> discord.ui.TextDisplay:
    return discord.ui.TextDisplay(f"## {text}")


def text(body: str) -> discord.ui.TextDisplay:
    return discord.ui.TextDisplay(body)


def small(body: str) -> discord.ui.TextDisplay:
    """Grey footnote text, like an embed footer."""
    return discord.ui.TextDisplay("\n".join(f"-# {line}" for line in body.split("\n")))


def divider() -> discord.ui.Separator:
    return discord.ui.Separator()


def card(*items: discord.ui.Item, color: discord.Color = Color.INFO):
    """A coloured card holding the screen, the way an embed would."""
    return discord.ui.Container(*items, accent_colour=color)


def row(*items: discord.ui.Item) -> discord.ui.ActionRow:
    return discord.ui.ActionRow(*items)


class OwnedLayout(discord.ui.LayoutView):
    """A V2 screen that belongs to one person: anyone else is told so, and its
    buttons grey out when it times out. Build it with `draw()` (called again
    by `redraw` after a change)."""

    def __init__(
        self,
        owner_id: int | None,
        *,
        hint: str = "",
        timeout: float | None = 300,
    ) -> None:
        super().__init__(timeout=timeout)
        self.owner_id = owner_id  # None: anyone can use it
        self.hint = hint
        self.message: discord.Message | None = None

    def draw(self) -> None:
        """Add this screen's items; overridden by each screen."""

    def redraw(self) -> None:
        self.clear_items()
        self.draw()
        if self.content_length() > MAX_TEXT:
            raise ValueError(f"{type(self).__name__} has too much text for Discord")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.owner_id is None or interaction.user.id == self.owner_id:
            return True
        await refuse(interaction, f"These buttons aren't yours. {self.hint}".strip())
        return False

    async def on_timeout(self) -> None:
        for item in self.walk_children():
            if hasattr(item, "disabled") and not getattr(item, "url", None):
                item.disabled = True
        try:
            if self.message is not None:
                await self.message.edit(view=self)
        except discord.HTTPException:
            pass  # deleted, or too old to edit

    async def show(self, interaction: discord.Interaction) -> None:
        """Redraw onto the message this interaction came from (a click)."""
        self.redraw()
        await interaction.response.edit_message(
            content=None, embed=None, attachments=[], view=self
        )

    async def open(self, interaction: discord.Interaction) -> None:
        """Send as the reply to a command (not yet answered)."""
        self.redraw()
        await interaction.response.send_message(view=self)
        self.message = await interaction.original_response()
