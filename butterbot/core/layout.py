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

from butterbot.core.cooldown import Cooldown, wait_text
from butterbot.core.embeds import Color
from butterbot.core.replies import refuse
from butterbot.core.views import Owned

MAX_TEXT = 4000  # Discord's limit for all text on one V2 message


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


def section(body: str, accessory: discord.ui.Item) -> discord.ui.Section:
    """A line of text with a button (or picture) beside it."""
    return discord.ui.Section(text(body), accessory=accessory)


def button(label: str, callback=None, **kwargs) -> discord.ui.Button:
    """A button that runs `callback(interaction)`; none for a greyed-out one."""
    made = discord.ui.Button(label=label, disabled=callback is None, **kwargs)
    if callback is not None:
        made.callback = callback
    return made


class OwnedLayout(Owned, discord.ui.LayoutView):
    """A V2 screen that belongs to one person, like OwnedView: anyone else is
    told so, and its buttons grey out when it times out. Build it in `draw()`
    (called again by `redraw` after a change)."""

    def __init__(
        self,
        owner_id: int | None,
        *,
        hint: str = "",
        timeout: float | None = 300,
        origin: discord.Interaction | None = None,
    ) -> None:
        super().__init__(timeout=timeout)
        self.own(owner_id, hint, origin)

    def draw(self) -> None:
        """Add this screen's items; overridden by each screen."""

    def redraw(self) -> None:
        self.clear_items()
        self.draw()  # add_item already refuses a 41st component
        if self.content_length() > MAX_TEXT:
            raise ValueError(f"{type(self).__name__} has too much text for Discord")

    async def show(self, interaction: discord.Interaction, **edit) -> None:
        """Redraw onto the message this interaction came from (a click, answered
        or deferred), clearing any old embed. Attachments stay unless `edit`
        replaces them (e.g. attachments=[a new chart file])."""
        self.redraw()
        # The newest click's token lasts longest: close() edits through it
        # when there's no message (a private screen, or one switched in).
        self.origin = interaction
        clear = {"content": None, "embed": None, **edit}
        if interaction.response.is_done():
            await interaction.edit_original_response(view=self, **clear)
        else:
            await interaction.response.edit_message(view=self, **clear)

    async def open(self, interaction: discord.Interaction, **send) -> None:
        """Send as the reply to a command, also after a defer; extra keyword
        arguments go to the send, e.g. ephemeral=True."""
        self.redraw()
        self.origin = interaction
        if interaction.response.is_done():
            message = await interaction.followup.send(view=self, wait=True, **send)
        else:
            await interaction.response.send_message(view=self, **send)
            message = await interaction.original_response()
        # A private message is only editable through an interaction's token,
        # which expires: close() then uses the newest click (see show).
        self.message = None if send.get("ephemeral") else message


async def begin_refresh(
    interaction: discord.Interaction, cooldown: Cooldown, key, what: str
) -> bool:
    """A Refresh button's first step: refuse if `key` was looked up less than
    the cooldown ago (shared by everyone: the API's limit is), otherwise start
    the cooldown and defer. True: go on and fetch; if the fetch fails, call
    cooldown.clear(key) so it can be tried again (unless the API said wait)."""
    if left := cooldown.left(key):
        await refuse(
            interaction,
            f"{what} was looked up moments ago. Refresh again in {wait_text(left)}.",
        )
        return False
    cooldown.start(key)
    await interaction.response.defer()
    return True
