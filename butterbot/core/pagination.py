"""A paged embed with First/Previous/Next/Last buttons. Subclasses build each page
in generate_embed(), or pass pre-built embeds.

page_buttons() gives just a Previous/Next pair, for a view that rebuilds its own
items (tabs, a picker) and has pages on one part of it.

lasting() pages are for posts meant to stay usable (the daily leaderboards):
their buttons never time out and survive restarts."""

from collections.abc import Awaitable, Callable

import discord

from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.core.views import UNTIL_RESTART, OwnedView

logger = setup_logger("Pages")

# First/Last only appear when there are at least this many pages.
JUMP_BUTTONS_FROM = 3
STEPS = (("Previous", "◀️", -1), ("Next", "▶️", 1))  # every pager's two buttons


def page_count(rows: int, per_page: int) -> int:
    """Pages for this many rows; an empty list still has one (empty) page."""
    return max(1, -(-rows // per_page))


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
    for label, emoji, step in STEPS:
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
        timeout: float | None = UNTIL_RESTART,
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
            self.max_page = page_count(len(data), entries_per_page) - 1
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
        self.max_page = page_count(len(data), self.entries_per_page) - 1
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


# ---------------- Lasting pages ----------------
#
# Buttons on posts meant to last (the daily leaderboards) keep working after the
# view would time out and after a restart: each button's custom_id says which
# board (`key`), which part of it (`arg`) and which page it opens, and a click
# draws that page fresh from the board's renderer.

# A renderer draws a page as a V2 post (core.layout.Post): a card, and the
# lasting menu and Previous/Next.
Render = Callable[[discord.Interaction, str, int], Awaitable[discord.ui.LayoutView]]
_renderers: dict[str, Render] = {}
GONE = "This board can't be opened any more. Run the command for the latest."
BROKEN = "Couldn't load that page. Try again in a moment, or run the command."


def lasting(bot, key: str, render: Render) -> None:
    """Make the pages called `key` work for good. Call it in the cog's
    cog_load (and forget(key) in cog_unload); render(interaction, arg, page)
    draws a page, e.g. with lasting_list. The page asked for may be past the
    end: the board may have shrunk since the post."""
    _renderers[key] = render
    bot.add_dynamic_items(LastingPage, LastingChoice)


def forget(key: str) -> None:
    """A cog unloading: its old posts' buttons say so instead of running it."""
    _renderers.pop(key, None)


async def show_lasting(
    interaction: discord.Interaction, key: str, arg: str, page: int
) -> None:
    render = _renderers.get(key)
    if render is None:
        await refuse(interaction, GONE)
        return
    # Answer within Discord's 3 seconds, then draw: the page reads the database.
    await interaction.response.defer()
    try:
        view = await render(interaction, arg, page)
    except Exception:
        logger.exception(f"Couldn't draw {key} {arg!r} page {page}")
        await refuse(interaction, BROKEN)
        return
    # content and embed cleared: a post from before V2 becomes the card.
    await interaction.edit_original_response(view=view, content=None, embed=None)


class LastingPage(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"lp:(?P<key>\w+):(?P<arg>\w*):(?P<page>\d+):(?P<way>[pn])",
):
    """Previous or Next on a lasting board. The direction is in the id too,
    so the two buttons never share one."""

    def __init__(self, key: str, arg: str, page: int, way: str, disabled=False):
        label, emoji, _ = STEPS[way == "n"]
        super().__init__(
            discord.ui.Button(
                label=label,
                emoji=emoji,
                style=discord.ButtonStyle.gray,
                custom_id=f"lp:{key}:{arg}:{page}:{way}",
                disabled=disabled,
            )
        )
        self.key, self.arg, self.page = key, arg, page

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["key"], match["arg"], int(match["page"]), match["way"])

    async def callback(self, interaction: discord.Interaction) -> None:
        await show_lasting(interaction, self.key, self.arg, self.page)


class LastingChoice(
    discord.ui.DynamicItem[discord.ui.Select], template=r"lc:(?P<key>\w+)"
):
    """A menu on a lasting board; the chosen value is the `arg` it opens."""

    def __init__(self, key: str, options: list[discord.SelectOption], placeholder=None):
        super().__init__(
            discord.ui.Select(
                custom_id=f"lc:{key}", options=options, placeholder=placeholder
            )
        )
        self.key = key

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["key"], item.options, item.placeholder)

    async def callback(self, interaction: discord.Interaction) -> None:
        await show_lasting(interaction, self.key, interaction.data["values"][0], 0)


def lasting_nav(key: str, arg: str, page: int, pages: int) -> list[discord.ui.Item]:
    """A board's lasting Previous/Next, in a row to go under its card, when
    there's more than one page. `page` must be in range (see clamp)."""
    if pages <= 1:
        return []
    return [
        discord.ui.ActionRow(
            LastingPage(key, arg, max(page - 1, 0), "p", page <= 0),
            LastingPage(key, arg, min(page + 1, pages - 1), "n", page >= pages - 1),
        )
    ]


def clamp(page: int, pages: int) -> int:
    return min(max(page, 0), pages - 1)
