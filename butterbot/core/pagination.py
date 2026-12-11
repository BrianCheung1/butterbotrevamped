"""A paged embed with First/Previous/Next/Last buttons. Subclasses build each page
in generate_embed(), or pass pre-built embeds.

page_buttons() gives just a Previous/Next pair, for a view that rebuilds its own
items (tabs, a picker) and has pages on one part of it."""

from collections.abc import Awaitable, Callable

import discord

from butterbot.core.views import OwnedView

# First/Last only appear when there are at least this many pages.
JUMP_BUTTONS_FROM = 3


def page_buttons(
    page: int,
    pages: int,
    go: Callable[[discord.Interaction, int], Awaitable[None]],
    *,
    row: int | None = None,
) -> list[discord.ui.Button]:
    """Previous and Next buttons for `page` of `pages` (0-based), disabled at the
    ends. A click calls go(interaction, new_page); go redraws the view."""
    buttons = []
    for label, emoji, step in (("Previous", "◀️", -1), ("Next", "▶️", 1)):
        target = page + step
        button = discord.ui.Button(
            label=label,
            emoji=emoji,
            style=discord.ButtonStyle.gray,
            disabled=not 0 <= target < pages,
            row=row,
        )

        async def turn(interaction: discord.Interaction, target: int = target) -> None:
            await go(interaction, target)

        button.callback = turn
        buttons.append(button)
    return buttons


class PaginatedView(OwnedView):
    """Pages through `data` (or `pre_built_embeds`).

    With `interaction` set, only that user can turn pages; with None, anyone can.
    """

    def __init__(
        self,
        data: list,
        interaction: discord.Interaction | None,
        entries_per_page: int = 10,
        timeout: float = 300,
        pre_built_embeds: list[discord.Embed] | None = None,
        owner_hint: str = "Run the command yourself to get your own copy.",
    ):
        super().__init__(
            interaction.user.id if interaction else None,
            hint=owner_hint,
            timeout=timeout,
            origin=interaction,
        )
        self.data = data
        self.pre_built_embeds = pre_built_embeds
        self.page = 0
        self.entries_per_page = entries_per_page
        if pre_built_embeds:
            self.max_page = len(pre_built_embeds) - 1
        else:
            self.max_page = max(0, (len(data) - 1) // entries_per_page)
        self._layout()
        self._sync_buttons()

    # ---------------- For subclasses ----------------

    def generate_embed(self) -> discord.Embed:
        """Override to build the current page, or pass pre_built_embeds."""
        if self.pre_built_embeds:
            return self.pre_built_embeds[self.page]
        raise NotImplementedError("Override generate_embed() or pass pre_built_embeds")

    def set_data(self, data: list) -> None:
        """Swap in new rows (e.g. another leaderboard) and go back to page 1."""
        self.data = data
        self.page = 0
        self.max_page = max(0, (len(data) - 1) // self.entries_per_page)
        self._layout()
        self._sync_buttons()

    # ---------------- Internals ----------------

    def _layout(self) -> None:
        """Show First/Last only with enough pages, keeping the buttons in order."""
        buttons = [self.first_button, self.prev_button, self.next_button]
        buttons.append(self.last_button)
        for button in buttons:
            self.remove_item(button)
        jumps = self.max_page + 1 >= JUMP_BUTTONS_FROM
        for button in buttons:
            if jumps or button not in (self.first_button, self.last_button):
                self.add_item(button)

    def _sync_buttons(self) -> None:
        at_start, at_end = self.page == 0, self.page >= self.max_page
        self.first_button.disabled = self.prev_button.disabled = at_start
        self.next_button.disabled = self.last_button.disabled = at_end

    async def _go(self, interaction: discord.Interaction, page: int) -> None:
        self.page = min(max(page, 0), self.max_page)
        self._sync_buttons()
        await interaction.response.edit_message(embed=self.generate_embed(), view=self)

    # ---------------- Buttons ----------------

    @discord.ui.button(emoji="⏮️", style=discord.ButtonStyle.gray, row=4)
    async def first_button(self, interaction: discord.Interaction, button):
        await self._go(interaction, 0)

    @discord.ui.button(
        label="Previous", emoji="◀️", style=discord.ButtonStyle.gray, row=4
    )
    async def prev_button(self, interaction: discord.Interaction, button):
        await self._go(interaction, self.page - 1)

    @discord.ui.button(label="Next", emoji="▶️", style=discord.ButtonStyle.gray, row=4)
    async def next_button(self, interaction: discord.Interaction, button):
        await self._go(interaction, self.page + 1)

    @discord.ui.button(emoji="⏭️", style=discord.ButtonStyle.gray, row=4)
    async def last_button(self, interaction: discord.Interaction, button):
        await self._go(interaction, self.max_page)
