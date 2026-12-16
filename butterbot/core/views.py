"""OwnedView: the base for buttons and menus that belong to one person.

- Someone else pressing them gets a private "These buttons aren't yours" note
  with the view's `hint` (e.g. "Run `/bank` to open your own."), instead of
  a silent "This interaction failed".
- When the view times out its buttons are greyed out (or taken off, with
  `remove_on_timeout = True`) on the message it's attached to. Link buttons
  keep working.

Set `message` after sending (or pass the `origin` interaction for replies only
the user sees), so the timeout can update it.
"""

import discord

from butterbot.core.replies import refuse


class Owned:
    """What OwnedView and core.layout.OwnedLayout share: the owner check and
    greying out on timeout. Mixed in before the discord.py view class."""

    remove_on_timeout = False  # True: take the buttons off instead of greying them

    def own(
        self, owner_id: int | None, hint: str, origin: discord.Interaction | None
    ) -> None:
        self.owner_id = owner_id  # None: anyone can use it
        self.hint = hint
        self.origin = origin  # the interaction that sent it, for its reply
        self.message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.owner_id is None or interaction.user.id == self.owner_id:
            return True
        note = f"These buttons aren't yours. {self.hint}".strip()
        await refuse(interaction, note)
        return False

    async def on_timeout(self) -> None:
        await self.close()

    def grey_out(self) -> None:
        for child in self.walk_children():
            if hasattr(child, "disabled") and not getattr(child, "url", None):
                child.disabled = True  # link buttons keep working

    async def close(self, **edit) -> None:
        """Grey out (or remove) the buttons and update the message; extra
        keyword arguments go to the edit, e.g. content=None."""
        self.grey_out()
        # A layout is the whole message: it can only grey out, never come off.
        remove = self.remove_on_timeout and isinstance(self, discord.ui.View)
        view = None if remove else self
        try:
            if self.message is not None:
                await self.message.edit(view=view, **edit)
            elif self.origin is not None:
                await self.origin.edit_original_response(view=view, **edit)
        except discord.HTTPException:
            pass  # deleted, or too old to edit


class OwnedView(Owned, discord.ui.View):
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


def tab_button(
    label: str,
    emoji: str | None,
    active: bool,
    callback,
    *,
    row: int | None = None,
    reopen: bool = False,
) -> discord.ui.Button:
    """One tab of a tabbed panel, in the one style every panel uses: the open
    tab blue and not pressable, the others grey. `reopen` keeps the open tab
    pressable, e.g. to go back to its list from a page inside it."""
    button = discord.ui.Button(
        label=label,
        emoji=emoji,
        style=discord.ButtonStyle.primary if active else discord.ButtonStyle.secondary,
        disabled=active and not reopen,
        row=row,
    )
    button.callback = callback
    return button
