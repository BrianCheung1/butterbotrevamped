"""Lasting screens (decision 0015): a command's screen whose buttons and menus
keep working after a restart or a crash, like the nightly posts.

Nothing is kept in memory. Every control's custom_id says which screen it
belongs to (`key`), who may press it (`owner`, 0 for anyone) and what to
draw (`state`, a short string the screen reads back). A click draws the
screen again from those, fresh from the database, so the post never greys
out and old posts keep working.

- A screen registers its renderer once, in the cog's cog_load:
  `lasting.register(bot, key, render)`, and `forget(key)` in cog_unload.
  render(interaction, owner, state) returns the new view, a `layout.Post`
  (or a `layout.Still` once nothing is left to press), or None when it
  answered the click itself (a refusal, after the click was deferred).
- It builds its controls with `button(...)`, `tab(...)`, `pages(...)` and
  `menu(...)`. The state of a control is what that click draws, e.g.
  "pi.a.fb.2" for a tab, the time span, the tab's board and a page.
- Every control on one message needs its own custom_id, so each has a short
  `slot` too (two controls can open the same state: a greyed tab and a
  greyed Previous both draw the page that's open).
- custom_ids are at most 100 characters: keep states short.
- Someone else pressing an owner's control gets the page that control opens
  privately, drawn with them as its owner, so they can carry on from there.
  It replaces their last copy of that screen (views.PRIVATE).
"""

import asyncio
import re
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

import discord

from butterbot.core import activity
from butterbot.core.logger import setup_logger
from butterbot.core.pagination import STEPS
from butterbot.core.replies import NO_PINGS, refuse
from butterbot.core.views import PRIVATE, tab_style

logger = setup_logger("Lasting")

Render = Callable[
    [discord.Interaction, int, str], Awaitable[discord.ui.LayoutView | None]
]
_screens: dict[str, Render] = {}  # key: render
GONE = "This screen can't be opened any more. Run the command again."
BROKEN = "Couldn't load that. Try again in a moment, or run the command again."
ID_LIMIT = 100  # Discord's longest custom_id
STATE = r"[\w.\-]*"  # what a state may hold: letters, digits, _ . -
UNKNOWN_INTERACTION = 10062  # Discord: a click answered after its 3 s
_WORD, _STATE = re.compile(r"\w+"), re.compile(STATE)


def register(bot, key: str, render: Render) -> None:
    """Make screen `key` lasting."""
    _screens[key] = render
    bot.add_dynamic_items(Press, Choose)


def forget(key: str) -> None:
    """A cog unloading: its old posts say so instead of running it."""
    _screens.pop(key, None)


async def redraw(
    interaction: discord.Interaction, key: str, owner: int, state: str
) -> None:
    """A click on a lasting screen: check who pressed it, then draw `state`
    onto the message the click came from."""
    activity.start(activity.from_interaction(interaction, f"A click on {key}"))
    render = _screens.get(key)
    if render is None:
        await refuse(interaction, GONE)
        return
    if owner and interaction.user.id != owner:
        await _copy(interaction, key, render, state)
        return
    # Answer within Discord's 3 seconds, then draw: the screen reads the database.
    late = False
    try:
        await interaction.response.defer()
    except discord.NotFound as e:
        if e.code != UNKNOWN_INTERACTION:
            raise
        # Too late to answer (a busy moment): still draw what was asked,
        # straight onto the message, as OwnedLayout.show does.
        logger.warning(f"A click on {key} came too late: drawing it another way")
        late = True
    message = interaction.message
    async with _one_at_a_time(message.id if message else None):
        try:
            view = await render(interaction, owner, state)
        except Exception as e:
            if late and isinstance(e, discord.NotFound):
                return  # a refusal in render: too late to answer at all
            logger.exception(f"Couldn't draw {key} {state!r}")
            if not late:
                await refuse(interaction, BROKEN)
            return
        if view is None:  # render answered the click itself
            return
        # content and embed cleared: a message from before V2 becomes the card.
        if not late:
            try:
                await interaction.edit_original_response(
                    view=view, content=None, embed=None
                )
            except discord.HTTPException as e:  # deleted, or Discord refused it
                logger.warning(f"Couldn't draw {key} {state!r}: {e}")
                try:
                    await refuse(interaction, BROKEN)
                except discord.HTTPException:
                    pass
        elif message is not None:
            try:
                await message.edit(
                    view=view, content=None, embed=None, allowed_mentions=NO_PINGS
                )
            except discord.HTTPException as e:
                logger.warning(f"Couldn't draw a late click on {key}: {e}")


async def _copy(
    interaction: discord.Interaction, key: str, render: Render, state: str
) -> None:
    """Someone else's click on an owner's screen: the page it opens, sent to
    them privately with them as its owner (the owner's post is unchanged)."""
    user = interaction.user.id
    try:
        await interaction.response.defer(ephemeral=True, thinking=True)
    except discord.NotFound as e:
        if e.code != UNKNOWN_INTERACTION:
            raise
        logger.warning(f"A click on someone's {key} came too late to answer")
        return  # nothing can reach them now
    try:
        view = await render(interaction, user, state)
        if view is None:  # render answered the click itself
            return
        message = await interaction.followup.send(view=view, ephemeral=True, wait=True)
    except Exception:
        logger.exception(f"Couldn't copy {key} {state!r}")
        try:
            await refuse(interaction, BROKEN)
        except discord.HTTPException:
            pass
        return
    await PRIVATE.keep(user, f"lasting:{key}", view, message)


# Clicks on one message draw one at a time, in the order they came: a slow
# draw (a tab that reads saved games) can't land after a newer quick one.
_drawing: dict[int, tuple[asyncio.Lock, int]] = {}  # message id: (lock, clicks)


@asynccontextmanager
async def _one_at_a_time(message_id: int | None):
    if message_id is None:
        yield
        return
    lock, clicks = _drawing.get(message_id, (asyncio.Lock(), 0))
    _drawing[message_id] = (lock, clicks + 1)
    try:
        async with lock:
            yield
    finally:
        lock, clicks = _drawing[message_id]
        if clicks <= 1:
            del _drawing[message_id]  # nothing waiting: don't keep it
        else:
            _drawing[message_id] = (lock, clicks - 1)


def _custom_id(prefix: str, key: str, owner: int, slot: str, state: str = "") -> str:
    """The id a control's template reads back; refused when it couldn't be
    (a button whose id doesn't match would do nothing when pressed)."""
    if not (_WORD.fullmatch(key) and _WORD.fullmatch(slot) and _STATE.fullmatch(state)):
        raise ValueError(
            f"Key, slot or state has a character ids can't hold: {state!r}"
        )
    custom_id = f"{prefix}:{key}:{owner}:{slot}:{state}"
    if len(custom_id) > ID_LIMIT:
        raise ValueError(f"State too long for a custom_id: {custom_id!r}")
    return custom_id


class Press(
    discord.ui.DynamicItem[discord.ui.Button],
    template=rf"ls:(?P<key>\w+):(?P<owner>\d+):(?P<slot>\w+):(?P<state>{STATE})",
):
    """A button on a lasting screen: pressing it draws `state`."""

    def __init__(self, key: str, owner: int, slot: str, state: str, button) -> None:
        button.custom_id = _custom_id("ls", key, owner, slot, state)
        super().__init__(button)
        self.key, self.owner, self.state = key, owner, state

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(
            match["key"], int(match["owner"]), match["slot"], match["state"], item
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        await redraw(interaction, self.key, self.owner, self.state)


class Choose(
    discord.ui.DynamicItem[discord.ui.Select],
    template=r"lm:(?P<key>\w+):(?P<owner>\d+):(?P<slot>\w+):",
):
    """A menu on a lasting screen: each option's value is the state it draws."""

    def __init__(self, key: str, owner: int, slot: str, select) -> None:
        select.custom_id = _custom_id("lm", key, owner, slot)
        for option in select.options:
            if len(option.value) > ID_LIMIT:
                raise ValueError(f"State too long: {option.value!r}")
            if not _STATE.fullmatch(option.value):
                raise ValueError(
                    f"State has a character ids can't hold: {option.value!r}"
                )
        super().__init__(select)
        self.key, self.owner = key, owner

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["key"], int(match["owner"]), match["slot"], item)

    async def callback(self, interaction: discord.Interaction) -> None:
        await redraw(interaction, self.key, self.owner, self.item.values[0])


def button(
    key: str,
    owner: int,
    slot: str,
    state: str,
    label: str | None = None,
    *,
    emoji: str | None = None,
    style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    disabled: bool = False,
) -> Press:
    return Press(
        key,
        owner,
        slot,
        state,
        discord.ui.Button(label=label, emoji=emoji, style=style, disabled=disabled),
    )


def tab(
    key: str, owner: int, slot: str, state: str, label: str, emoji, active: bool
) -> Press:
    """One tab, in the style every tabbed panel uses (views.tab_button): the
    open tab blue and not pressable, the others grey."""
    return button(
        key, owner, slot, state, label, emoji=emoji, style=tab_style(active),
        disabled=active,
    )  # fmt: skip


def pages(
    key: str, owner: int, page: int, count: int, state: Callable[[int], str]
) -> list[Press]:
    """Previous and Next (pagination.page_buttons' look), greyed at the ends;
    state(page) is what each draws."""
    found = []
    for label, emoji, step in STEPS:
        target = page + step
        inside = 0 <= target < count
        found.append(
            button(
                key,
                owner,
                "p" if step < 0 else "n",
                state(target if inside else page),
                label,
                emoji=emoji,
                disabled=not inside,
            )
        )
    return found


def menu(
    key: str,
    owner: int,
    slot: str,
    options: list[discord.SelectOption],
    placeholder: str | None = None,
) -> Choose:
    """A menu whose options' values are the states they draw."""
    return Choose(
        key, owner, slot, discord.ui.Select(placeholder=placeholder, options=options)
    )
