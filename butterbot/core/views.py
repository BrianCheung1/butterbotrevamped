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

from butterbot.core.embeds import error_embed


class OwnedView(discord.ui.View):
    remove_on_timeout = False  # True: take the buttons off instead of greying them

    def __init__(
        self,
        owner_id: int | None,
        *,
        hint: str = "",
        timeout: float | None = 300,
        origin: discord.Interaction | None = None,
    ) -> None:
        super().__init__(timeout=timeout)
        self.owner_id = owner_id  # None: anyone can use it
        self.hint = hint
        self.origin = origin  # the interaction that sent it, for its reply
        self.message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.owner_id is None or interaction.user.id == self.owner_id:
            return True
        note = f"These buttons aren't yours. {self.hint}".strip()
        await interaction.response.send_message(embed=error_embed(note), ephemeral=True)
        return False

    async def on_timeout(self) -> None:
        await self.close()

    async def close(self, **edit) -> None:
        """Grey out (or remove) the buttons and update the message; extra
        keyword arguments go to the edit, e.g. content=None."""
        for child in self.children:
            if not getattr(child, "url", None):  # link buttons keep working
                child.disabled = True
        view = None if self.remove_on_timeout else self
        try:
            if self.message is not None:
                await self.message.edit(view=view, **edit)
            elif self.origin is not None:
                await self.origin.edit_original_response(view=view, **edit)
        except discord.HTTPException:
            pass  # deleted, or too old to edit
