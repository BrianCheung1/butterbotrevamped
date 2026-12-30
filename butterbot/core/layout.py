"""Components V2 screens in the bot's style (decision 0005).

A V2 message is built from text blocks inside a coloured card instead of an
embed. Features never subclass `discord.ui.LayoutView` themselves: they use
`OwnedLayout` (one person's screen, like `views.OwnedView`) and build its card
with `card`, `heading`, `small` and `divider`.

A V2 message can't carry an embed or content, and Discord can't turn it back
into an embed message: `show` clears both whenever it puts a layout on a
message, so a screen that started as an embed can switch to a layout.
"""

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

import discord

from butterbot.core import lasting
from butterbot.core.clock import utcnow
from butterbot.core.cooldown import Cooldown, wait_text
from butterbot.core.embeds import Color, clip, relative
from butterbot.core.logger import setup_logger
from butterbot.core.pagination import clamp, lasting_nav, page_buttons, page_count
from butterbot.core.replies import NO_PINGS, refuse
from butterbot.core.views import PANELS, UNTIL_RESTART, Owned

UNKNOWN_INTERACTION = 10062  # Discord: a click answered after its 3 s
SLOW_CLICK = 1.5  # seconds: a click this old when answered is logged
logger = setup_logger("Panels")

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


def picture(url: str, alt: str) -> discord.ui.Thumbnail:
    """A thumbnail with its alt text (what a screen reader says for it):
    every screen's picture goes through here so none goes without."""
    return discord.ui.Thumbnail(url, description=alt[:1024])


def top(body: str, url: str | None, alt: str) -> discord.ui.Item:
    """A screen's heading lines beside its picture, or alone when there's
    no picture."""
    return section(body, picture(url, alt)) if url else text(body)


@dataclass
class Page:
    """One page of a tabbed screen, in the shared shape (docs/ui-style.md):
    its name and icon for the heading, 2-3 headline facts beside the
    picture, the rest, and a footnote for the bottom."""

    name: str  # "Games", "Overview • This act"
    icon: str
    headline: str = ""
    body: list[discord.ui.Item] = field(default_factory=list)
    footnote: str | None = None


def page_items(
    subject: str, page: Page, url: str | None = None, alt: str = ""
) -> list[discord.ui.Item]:
    """A page's card items: `## icon subject`, the page's name and its
    headline beside the picture, then the body, then the footnote."""
    head = f"## {page.icon} {subject}\n-# {page.name}"
    if page.headline:
        head += f"\n{page.headline}"
    items = [top(head, url, alt)]
    if page.body:
        items += [divider(), *page.body]
    if page.footnote:
        items.append(small(page.footnote))
    return items


def block(label: str, body: str) -> discord.ui.TextDisplay:
    """A bold label over its lines: one part of a card (Numbers, Every place)."""
    return text(f"**{label}**\n{body}")


def section(body: str, accessory: discord.ui.Item) -> discord.ui.Section:
    """A line of text with a button (or picture) beside it."""
    return discord.ui.Section(text(body), accessory=accessory)


def button(label: str, callback=None, **kwargs) -> discord.ui.Button:
    """A button that runs `callback(interaction)`; none for a greyed-out one,
    which is grey whatever its style (a dimmed blue or green still looks
    pressable). A link button (url=) needs no callback."""
    link = "url" in kwargs  # opens the page itself: never greyed out
    if callback is None and not link:
        kwargs["style"] = discord.ButtonStyle.secondary
    made = discord.ui.Button(
        label=label, disabled=callback is None and not link, **kwargs
    )
    if callback is not None:
        made.callback = callback
    return made


def fit(parts: list[str], budget: int) -> list[str]:
    """Cut the longest parts to one length, as long as possible, so all of
    them fit in `budget` characters."""
    if sum(map(len, parts)) <= budget:
        return parts
    low, high = 1, max(map(len, parts))  # the longest a part may stay
    while low < high:
        cap = (low + high + 1) // 2
        if sum(min(len(p), cap) for p in parts) <= budget:
            low = cap
        else:
            high = cap - 1
    return [clip(p, low) for p in parts]


# A row of embeds.icon_rows: icons, then a box. Two or more make a table.
# Each repeat takes one emoji or one character, at most 12 (a few emojis):
# a nested repeat here backtracks without end on a long word such as a link.
ICON_ROW = re.compile(r"^(?:<a?:\w+:\d+>|[^\s`<]){1,12} `([^`]*)`", re.M)


def is_table(text: str) -> bool:
    """A code block (embeds.table) or icon rows (embeds.icon_rows): both need
    the full width, so never beside a picture, where they'd wrap on a phone."""
    return "```" in text or len(ICON_ROW.findall(text)) > 1


class Still(discord.ui.LayoutView):  # nothing to redraw: no draw()
    """A V2 card with nothing to press (e.g. /profile): no owner, no timer,
    nothing to grey out, so it isn't a panel. Send it with view=Still(...)."""

    def __init__(self, *items: discord.ui.Item) -> None:
        super().__init__(timeout=None)
        for item in items:
            self.add_item(item)
        if self.is_dispatchable():
            raise ValueError("Still has nothing to press: use OwnedLayout")
        if self.content_length() > MAX_TEXT:
            raise ValueError("Still has too much text for Discord")


class Post(discord.ui.LayoutView):
    """A public post that stays usable for good (the nightly leaderboards):
    no timer, and only lasting items (core.pagination's LastingPage and
    LastingChoice, or core.lasting's, which can belong to one owner) or links
    to press, so its buttons work after a restart
    and one Post can go to every server. Send it with view=Post(...)."""

    def __init__(self, *items: discord.ui.Item) -> None:
        super().__init__(timeout=None)
        for item in items:
            self.add_item(item)
        for child in self.walk_children():
            pressable = isinstance(child, (discord.ui.Button, discord.ui.Select))
            if pressable and not getattr(child, "url", None):
                raise ValueError("A Post only holds lasting items and links")
        if self.content_length() > MAX_TEXT:
            raise ValueError("Post has too much text for Discord")


def lasting_list(
    key: str,
    rows: list,
    per_page: int,
    page_items: Callable[[list, int], list[discord.ui.Item]],
    page: int,
    *footer: str,
) -> Post:
    """One page of a plain list board as a lasting post: a card of
    page_items(rows on the page, first row's place), its footnote ("Page 2/3"
    first when there are pages), and Previous/Next under it. A page past the
    end shows the last one."""
    pages = page_count(len(rows), per_page)
    page = clamp(page, pages)
    start = page * per_page
    parts = (f"Page {page + 1}/{pages}", *footer) if pages > 1 else footer
    items = page_items(rows[start : start + per_page], start)
    if parts:
        items.append(small(" • ".join(parts)))
    return Post(card(*items), *lasting_nav(key, "", page, pages))


def owned_list(
    key: str,
    owner: int,
    rows: list,
    per_page: int,
    page_items: Callable[[list, int], list[discord.ui.Item]],
    page: int,
    *footer: str,
) -> Post:
    """lasting_list for a command's list (decision 0015): the same page, with
    core.lasting's Previous/Next that only `owner` can press; each draws the
    page number as its state."""
    pages = page_count(len(rows), per_page)
    page = clamp(page, pages)
    start = page * per_page
    parts = (f"Page {page + 1}/{pages}", *footer) if pages > 1 else footer
    items = page_items(rows[start : start + per_page], start)
    if parts:
        items.append(small(" • ".join(parts)))
    nav = [row(*lasting.pages(key, owner, page, pages, str))] if pages > 1 else []
    return Post(card(*items), *nav)


def page_number(state: str) -> int:
    """A page from a lasting state ("3"); 0 for anything else (only ASCII
    digits: int() refuses some characters isdigit() allows, like "²")."""
    return int(state) if state.isascii() and state.isdigit() else 0


class Drawn(discord.ui.LayoutView):
    """A layout built in `draw()` and rebuilt by `redraw()`, which checks
    Discord's text limit. Features extend OwnedLayout or LastingLayout."""

    def draw(self) -> None:
        """Add this screen's items; overridden by each screen."""

    def redraw(self) -> None:
        self.clear_items()
        self.draw()  # add_item already refuses a 41st component
        if self.content_length() > MAX_TEXT:
            raise ValueError(f"{type(self).__name__} has too much text for Discord")


class LastingLayout(Drawn):
    """A V2 panel for everyone that keeps working after a restart (the lottery
    panel): no owner, no timer, and not in PANELS, so a restart doesn't grey
    it out. Every button needs a fixed custom_id, and the cog registers one
    instance with `bot.add_view` in cog_load so old posts' clicks still
    arrive. Its post is edited with `view=` and `embed=None` (an old embed
    post becomes V2)."""

    def __init__(self) -> None:
        super().__init__(timeout=None)


class PrivatePanels:
    """Each person's newest private panel of each kind (decision 0013). A
    private message can't be edited by a later command or click, so opening
    the same kind again deletes the old one instead: a few clicks leave one
    panel, not a pile. Deleting works while the old token lasts (15 minutes);
    past that, or once dismissed, the old one just stays."""

    def __init__(self) -> None:
        self._latest: dict[tuple[int, str], tuple[OwnedLayout, object]] = {}

    async def replace(self, panel: "OwnedLayout", message) -> None:
        """`panel` was just sent privately on `message`: delete the owner's
        previous one of its kind."""
        if panel.owner_id is None:
            return
        key = (panel.owner_id, panel.private_kind or type(panel).__name__)
        old = self._latest.get(key)
        self._latest[key] = (panel, message)
        if old is None or old[0] is panel:
            return
        old_panel, old_message = old
        old_panel.stop()  # it won't time out onto a deleted message
        try:
            await old_message.delete()
        except discord.HTTPException:
            pass  # dismissed, or too old to delete

    def clear(self) -> None:
        """Forget every panel (tests)."""
        self._latest.clear()


PRIVATE = PrivatePanels()


class OwnedLayout(Owned, Drawn):
    """A V2 screen that belongs to one person, like OwnedView: anyone else is
    told so, and its buttons grey out when it times out. Build it in `draw()`
    (called again by `redraw` after a change). Sent privately, it replaces
    the owner's last private panel of the same `private_kind` (its class
    name unless set): PrivatePanels."""

    private_kind: str | None = None  # panels that replace each other share one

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
        # A click and background work (update) take turns to redraw and edit:
        # otherwise Discord can keep one edit's buttons while the bot listens
        # for the other's, and every later click goes unanswered.
        self._editing = asyncio.Lock()
        self.gone = False  # its message was deleted: nothing left to redraw

    async def show(self, interaction: discord.Interaction, **edit) -> None:
        """Redraw onto the message this interaction came from (a click, answered
        or deferred, or a deferred command's reply), clearing any old embed.
        Attachments stay unless `edit` replaces them (e.g. attachments=[a new
        chart file])."""
        async with self._editing:
            self.redraw()
            # The newest click's token lasts longest: close() edits through it
            # when there's no message (a private screen, or one switched in).
            before, self.origin = self.origin, interaction
            clear = {"content": None, "embed": None, **edit}
            if not interaction.response.is_done():
                try:
                    await interaction.response.edit_message(view=self, **clear)
                except discord.NotFound as e:
                    if e.code != UNKNOWN_INTERACTION:
                        raise
                    logger.warning(
                        f"{type(self).__name__} click answered too late "
                        f"({_age(interaction):.1f} s old): redrawing another way"
                    )
                    # The click came too late to answer (Discord allows 3 s).
                    # The redraw's new items only listen once they're on the
                    # message, so put them there another way: otherwise the
                    # message keeps the old items and every later click is
                    # dropped.
                    self.origin = before
                    await self.edit_panel(self, **clear)
                    return
                if (age := _age(interaction)) > SLOW_CLICK:
                    logger.warning(f"{type(self).__name__} click {age:.1f} s old")
                return
            message = await interaction.edit_original_response(view=self, **clear)
            # Keep a public message to edit later, like open() (a private one is
            # only editable through the newest click's token).
            if self.message is None and not message.flags.ephemeral:
                self.message = message

    async def update(self) -> None:
        """Redraw onto `self.message` outside a click (background work, e.g.
        more games loaded), staying greyed out if the screen timed out. If
        someone deleted the message, the screen stops and `gone` is set, so
        background work can stop too (nothing to show it on)."""
        if self.gone:
            return
        async with self._editing:
            self.redraw()
            if self.is_finished():
                self.grey_out()
            try:
                await self.message.edit(
                    view=self, content=None, embed=None, allowed_mentions=NO_PINGS
                )
            except discord.NotFound:  # deleted while it loaded
                self.gone = True
                self.stop()
                return
        PANELS.track(self)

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
        PANELS.track(self)  # on a message now: it counts toward the limit
        if send.get("ephemeral"):
            await PRIVATE.replace(self, message)


def _age(interaction: discord.Interaction) -> float:
    """Seconds since Discord made this interaction (its 3 s answer limit)."""
    return (utcnow() - interaction.created_at).total_seconds()


def newest(times) -> datetime | None:
    """The latest of these times, skipping None; None if there are none."""
    return max(filter(None, times), default=None)


def ranks_updated(when: datetime | None) -> str:
    """A ranked leaderboard's freshness for its footer (Discord timestamps
    render in V2 text, unlike an embed footer)."""
    if when is None:
        return "Ranks refresh every 6 hours"
    return f"Ranks updated {relative(when)}, every 6 hours"


class PagedList(OwnedLayout):
    """A list in pages of `per_page` rows (a leaderboard) for one person: a
    card per page, Previous/Next under it only when there's more than one.
    Each screen draws a page's card items in `page_items(rows, start)`
    (`start`: the first row's 0-based place in the whole list). A private
    list passes `timeout` (it can only be edited for 15 minutes)."""

    def __init__(
        self,
        owner_id: int | None,
        rows: list,
        per_page: int,
        *,
        hint: str = "",
        origin: discord.Interaction | None = None,
        timeout: float | None = UNTIL_RESTART,
    ) -> None:
        super().__init__(owner_id, hint=hint, timeout=timeout, origin=origin)
        self.rows, self.per_page, self.page = rows, per_page, 0

    @property
    def pages(self) -> int:
        return page_count(len(self.rows), self.per_page)

    def page_items(self, rows: list, start: int) -> list[discord.ui.Item]:
        """This page's card items; overridden by each list."""
        raise NotImplementedError

    def footer(self, *parts: str) -> discord.ui.TextDisplay:
        """The card's grey footnote: "Page 2/3" first when there are pages."""
        if self.pages > 1:
            parts = (f"Page {self.page + 1}/{self.pages}", *parts)
        return small(" • ".join(parts))

    def draw(self) -> None:
        start = self.page * self.per_page
        rows = self.rows[start : start + self.per_page]
        self.add_item(card(*self.page_items(rows, start)))
        if self.pages > 1:
            self.add_item(row(*page_buttons(self.page, self.pages, self._turn)))

    async def _turn(self, interaction: discord.Interaction, page: int) -> None:
        self.page = page
        await self.show(interaction)

    async def open(self, interaction: discord.Interaction, **send) -> None:
        await super().open(interaction, **send)
        if self.pages <= 1:
            self.stop()  # nothing to press: don't hold a panel slot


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
