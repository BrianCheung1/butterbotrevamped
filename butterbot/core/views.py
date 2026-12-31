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
import weakref
from datetime import datetime, timedelta
from functools import partial

import discord

from butterbot.core import activity, background
from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.core.replies import NO_PINGS, refuse

logger = setup_logger("Panels")

# Seconds to grey out open panels when the bot stops (systemd allows 20 in all).
# Edits through a channel share Discord's limit of about 5 per 5 seconds there.
CLOSE_ON_STOP = 12
TOKEN_LIFE = timedelta(minutes=14)  # an interaction's token lasts 15 minutes
PANEL_LIMIT = 50  # panels with no timer kept open at once (all features)
# The timeout of a public panel you only look through (decision 0006): it works
# until the bot restarts, then greys out. Games, bets, private panels (only
# editable for 15 minutes) and forms keep a timer instead.
UNTIL_RESTART = None
# A private copy of someone else's panel (Owned.open_copy): a private message
# can only be edited for 15 minutes.
COPY_TIMEOUT = 600
UNKNOWN_INTERACTION = 10062  # Discord: a click answered after its 3 s
COPY_FAILED = "Couldn't open your own copy. Try again, or run the command yourself."


class Owned:
    """What OwnedView and core.layout.OwnedLayout share: the owner check and
    greying out on timeout. Mixed in before the discord.py view class."""

    # True: take the buttons off instead of greying them. Only for a one-off
    # button under a result ("Protected players", "Equip now"); a panel greys
    # out, so greyed always means "done: run the command again".
    remove_on_timeout = False
    # False: never greyed out to make room under PANEL_LIMIT. Only for a panel
    # there's at most one of per server and that ends on its own (the music
    # player, when the music stops); it still greys out when the bot stops.
    limited = True

    def own(
        self, owner_id: int | None, hint: str, origin: discord.Interaction | None
    ) -> None:
        self.owner_id = owner_id  # None: anyone can use it
        self.hint = hint
        self.origin = origin  # the interaction that sent it, for its reply
        self.message: discord.Message | None = None
        PANELS.track(self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        activity.start(activity.clicked(self, interaction))  # for the error log
        if self.owner_id is None or interaction.user.id == self.owner_id:
            PANELS.track(self)  # used: the last to grey out past the limit
            return True
        pressed = (interaction.data or {}).get("custom_id")
        if any(
            getattr(item, "anyone", False)
            and getattr(item, "custom_id", None) == pressed
            for item in self.walk_children()
        ):
            return True  # a button for anyone, e.g. How to play
        item = next(
            (
                i
                for i in self.walk_children()
                if getattr(i, "custom_id", None) == pressed
            ),
            None,
        )
        try:
            if await self.open_copy(interaction, item):
                return False  # they have their own copy now; this one is unchanged
        except Exception as e:
            if isinstance(e, discord.NotFound) and e.code == UNKNOWN_INTERACTION:
                logger.warning(
                    f"A click on someone's {type(self).__name__} came too late"
                )
                return False  # nothing can reach them now
            logger.exception(f"Couldn't copy {type(self).__name__}")
            try:
                await refuse(interaction, COPY_FAILED)
            except discord.HTTPException:
                pass
            return False
        note = f"These buttons aren't yours. {self.hint}".strip()
        await refuse(interaction, note)
        return False

    async def open_copy(
        self, interaction: discord.Interaction, pressed: discord.ui.Item | None
    ) -> bool:
        """Someone else pressed `pressed` on this panel. A panel worth sharing
        (a player's stats) sends them a private copy of itself that they own,
        opened where they pressed (a tab's `tab_key`, a menu's pick), with
        timeout=COPY_TIMEOUT, and returns True (also once it answered the
        click itself, e.g. a refusal). False (the default): they're told the
        buttons aren't theirs. A failure is logged and they're told so."""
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
        await self.edit_panel(None if remove else self, **edit)

    async def edit_panel(self, view, **edit) -> None:
        """Put `view` on this panel's message outside a click: through its
        message or newest click while the token lasts, else as the bot through
        the channel. Failures are dropped (deleted, or a private message)."""
        # A channel message is edited as the bot; an interaction's message or
        # reply only through a token, each lasting 15 minutes from its own
        # interaction: try the newest one that can still work.
        tries = []
        message = self.message
        if message is not None and not _by_token(message):
            tries.append(
                partial(message.edit, view=view, allowed_mentions=NO_PINGS, **edit)
            )
        tokens = []
        if self.origin is not None:
            tokens.append((self.origin.created_at, self.origin.edit_original_response))
        if message is not None and _by_token(message):
            tokens.append((message.created_at, message.edit))
        for sent, edit_via in sorted(tokens, key=lambda t: t[0], reverse=True):
            if utcnow() - sent <= TOKEN_LIFE:
                tries.append(
                    partial(edit_via, view=view, allowed_mentions=NO_PINGS, **edit)
                )
        for attempt in tries:
            try:
                await attempt()
                return
            except discord.HTTPException as e:
                if not token_ran_out(e):
                    logger.warning(f"{type(self).__name__} edit refused: {e}")
                    return  # deleted, or Discord refused: the channel can't help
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
            await channel.get_partial_message(message_id).edit(
                view=view, allowed_mentions=NO_PINGS, **edit
            )
        except discord.HTTPException:
            pass  # deleted, private (ephemeral), or a channel the bot isn't in


def _by_token(message: discord.Message) -> bool:
    """A message sent through an interaction, editable only with its token."""
    return isinstance(message, discord.WebhookMessage | discord.InteractionMessage)


def token_ran_out(error: discord.HTTPException) -> bool:
    """An interaction's token stops working 15 minutes after the command:
    Discord answers 401, or 404 Unknown Webhook (10015)."""
    return error.status == 401 or (error.status == 404 and error.code == 10015)


class OpenPanels:
    """Every Owned panel still open in this bot (decision 0006). When the bot
    stops, `close_all()` greys them out, so a restart leaves greyed buttons
    instead of ones that fail. Panels with no timer (timeout=None) last until
    then, at most `limit` of them: past that, the least recently used greys
    out, so what they hold can't pile up."""

    def __init__(self, limit: int = PANEL_LIMIT) -> None:
        self.limit = limit
        # By id(), least recently used first. Weak: a panel that was built but
        # never sent (its command failed) is freed as usual; a sent one is
        # held by discord.py until it stops.
        self._open: weakref.WeakValueDictionary[int, Owned] = (
            weakref.WeakValueDictionary()
        )
        self._closing: set[asyncio.Task] = set()

    def track(self, panel: "Owned") -> None:
        """A panel built or used: it's the newest now."""
        self._open.pop(id(panel), None)
        self._open[id(panel)] = panel
        for key, p in list(self._open.items()):
            if p.is_finished():
                self._open.pop(key, None)
        # Only panels on a message count toward the limit: one still being
        # built may never be sent, and mustn't push a working one out.
        lasting = [
            p
            for p in self._open.values()
            if p.timeout is None and p.limited and _sent(p)
        ]
        for old in lasting[: max(0, len(lasting) - self.limit)]:
            del self._open[id(old)]
            old.stop()
            task = background.run(old.close(), "Grey out an old panel")
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

    async def close_all(self) -> None:
        """The bot is stopping: grey out every open panel, quickly."""
        panels = list(self._open.values())
        self._open.clear()
        for panel in panels:
            panel.stop()  # a background redraw now greys out too
        if not panels:
            return
        closing = [asyncio.ensure_future(p.close()) for p in panels]
        done, left = await asyncio.wait(closing, timeout=CLOSE_ON_STOP)
        for task in left:
            task.cancel()
        if left:  # don't hold up the shutdown
            logger.warning(
                f"Stopped with {len(left)} of {len(panels)} panels not greyed"
            )

    def clear(self) -> None:
        """Forget every panel (tests)."""
        self._open.clear()


def _sent(panel: "Owned") -> bool:
    """On a message: we kept it, or discord.py filed the view under its id."""
    return panel.message is not None or getattr(panel, "_cache_key", None) is not None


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


def tab_style(active: bool) -> discord.ButtonStyle:
    """A tab's colour: the open tab blue, the others grey."""
    return discord.ButtonStyle.primary if active else discord.ButtonStyle.secondary


def tab_button(
    label: str,
    emoji: str | None,
    active: bool,
    callback,
    *,
    row: int | None = None,
    reopen: bool = False,
    key: str | None = None,
) -> discord.ui.Button:
    """One tab of a tabbed panel, in the one style every panel uses: the open
    tab blue and not pressable, the others grey. `reopen` keeps the open tab
    pressable, e.g. to go back to its list from a page inside it. `key` names
    the tab (`button.tab_key`), so a copy for someone else opens on it."""
    button = discord.ui.Button(
        label=label,
        emoji=emoji,
        style=tab_style(active),
        disabled=active and not reopen,
        row=row,
    )
    button.callback = callback
    button.tab_key = key
    return button


class PrivatePanels:
    """Each person's newest private panel of each kind (decision 0013). A
    private message can't be edited by a later command or click, so opening
    the same kind again deletes the old one instead: a few clicks leave one
    panel, not a pile. Deleting works while the old token lasts (15 minutes);
    past that, or once dismissed, the old one just stays."""

    def __init__(self) -> None:
        # (owner, kind): (panel, its message, when it was sent)
        self._latest: dict[tuple[int, str], tuple[object, object, datetime]] = {}

    async def replace(self, panel, message) -> None:
        """`panel` (an OwnedLayout) was just sent privately on `message`:
        delete the owner's previous one of its kind."""
        if panel.owner_id is None:
            return
        kind = panel.private_kind or type(panel).__name__
        await self.keep(panel.owner_id, kind, panel, message)

    async def keep(self, owner_id: int, kind: str, panel, message) -> None:
        """`panel` (any view, or None for a message with no buttons) was just
        sent privately to `owner_id` on `message`: delete their previous one
        of `kind`."""
        now = utcnow()
        # Past its token's life an old one can't be deleted: forget it, so
        # what the panels hold (a player's whole stats) isn't kept for good.
        self._latest = {
            k: v for k, v in self._latest.items() if now - v[2] < TOKEN_LIFE
        }
        key = (owner_id, kind)
        old = self._latest.get(key)
        self._latest[key] = (panel, message, now)
        if old is None or old[1] is message or (panel and old[0] is panel):
            return
        old_panel, old_message, _ = old
        if old_panel is not None:
            old_panel.stop()  # it won't time out onto a deleted message
        try:
            await old_message.delete()
        except discord.HTTPException:
            pass  # dismissed, or too old to delete

    def clear(self) -> None:
        """Forget every panel (tests)."""
        self._latest.clear()


PRIVATE = PrivatePanels()


PANELS = OpenPanels()  # this bot's open panels; main.py closes them on stop
