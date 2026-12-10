"""A paged embed with First/Previous/Next/Last buttons. Subclasses build each page
in generate_embed(), or pass pre-built embeds."""

import discord

from butterbot.core.embeds import error_embed

# First/Last only appear when there are at least this many pages.
JUMP_BUTTONS_FROM = 3


class PaginatedView(discord.ui.View):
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
        super().__init__(timeout=timeout)
        self.data = data
        self.pre_built_embeds = pre_built_embeds
        self.interaction = interaction  # None: anyone can page
        self.owner_hint = owner_hint
        self.message: discord.Message | None = None  # set when sent without one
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

    async def _allowed(self, interaction: discord.Interaction) -> bool:
        if self.interaction is None or interaction.user == self.interaction.user:
            return True
        await interaction.response.send_message(
            embed=error_embed(f"These buttons aren't yours. {self.owner_hint}"),
            ephemeral=True,
        )
        return False

    async def _go(self, interaction: discord.Interaction, page: int) -> None:
        if not await self._allowed(interaction):
            return
        self.page = min(max(page, 0), self.max_page)
        self._sync_buttons()
        await interaction.response.edit_message(embed=self.generate_embed(), view=self)

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        try:
            if self.interaction:
                await self.interaction.edit_original_response(view=self)
            elif self.message:
                await self.message.edit(view=self)
        except discord.HTTPException:
            pass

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
