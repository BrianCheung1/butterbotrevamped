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

import asyncio

import discord

from butterbot.core.replies import refuse

CLOSE_ON_STOP = 5  # seconds to grey out open panels when the bot stops
PANEL_LIMIT = 50  # panels with no timer kept open at once (all features)
# The timeout of a public panel you only look through (decision 0006): it works
# until the bot restarts, then greys out. Games, bets, private panels (only
# editable for 15 minutes) and forms keep a timer instead.
UNTIL_RESTART = None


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
        PANELS.track(self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.owner_id is None or interaction.user.id == self.owner_id:
            PANELS.track(self)  # used: the last to grey out past the limit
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
            return
        except discord.HTTPException:
            pass  # deleted, or its token ran out (15 minutes after the command)
        # Edit as the bot through the channel instead: that works with no
        # time limit wherever the bot can see the channel. A panel that only
        # kept its interaction (origin) still has its message id: discord.py
        # files every sent view under it (_cache_key).
        message_id = getattr(self.message, "id", None) or getattr(
            self, "_cache_key", None
        )
        channel = getattr(self.message, "channel", None) or getattr(
            self.origin, "channel", None
        )
        if not message_id or not hasattr(channel, "get_partial_message"):
            return
        try:
            await channel.get_partial_message(message_id).edit(view=view, **edit)
        except discord.HTTPException:
            pass  # deleted, private (ephemeral), or a channel the bot isn't in


class OpenPanels:
    """Every Owned panel still open in this bot (decision 0006). When the bot
    stops, `close_all()` greys them out, so a restart leaves greyed buttons
    instead of ones that fail. Panels with no timer (timeout=None) last until
    then, at most `limit` of them: past that, the least recently used greys
    out, so what they hold can't pile up."""

    def __init__(self, limit: int = PANEL_LIMIT) -> None:
        self.limit = limit
        self._open: dict[int, Owned] = {}  # by id(), least recently used first
        self._closing: set[asyncio.Task] = set()

    def track(self, panel: "Owned") -> None:
        """A panel opened or used: it's the newest now."""
        self._open.pop(id(panel), None)
        self._open[id(panel)] = panel
        self._open = {k: p for k, p in self._open.items() if not p.is_finished()}
        lasting = [p for p in self._open.values() if p.timeout is None]
        for old in lasting[: max(0, len(lasting) - self.limit)]:
            del self._open[id(old)]
            old.stop()
            task = asyncio.get_running_loop().create_task(old.close())
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

    async def close_all(self) -> None:
        """The bot is stopping: grey out every open panel, quickly."""
        panels, self._open = list(self._open.values()), {}
        for panel in panels:
            panel.stop()  # a background redraw now greys out too
        try:  # don't hold up the shutdown
            async with asyncio.timeout(CLOSE_ON_STOP):
                await asyncio.gather(
                    *(p.close() for p in panels), return_exceptions=True
                )
        except TimeoutError:
            pass

    def clear(self) -> None:
        """Forget every panel (tests)."""
        self._open = {}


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


PANELS = OpenPanels()  # this bot's open panels; main.py closes them on stop
