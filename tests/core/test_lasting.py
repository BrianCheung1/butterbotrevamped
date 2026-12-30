"""core.lasting: a command's screen whose controls say what to draw, so they
work after a restart or a crash (decision 0015)."""

from types import SimpleNamespace

import discord
import pytest

from butterbot.core import lasting, layout
from tests.fakes import (
    FakeInteraction,
    FakeMessage,
    FakeUser,
    layout_text,
    pick,
    press,
    redrawn,
)

BOT = SimpleNamespace(add_dynamic_items=lambda *_: None)


@pytest.fixture
def demo():
    """A lasting screen "demo" that shows its state, with a Next button."""
    drawn = []

    async def render(interaction, owner, state):
        drawn.append((owner, state))
        if state == "boom":
            raise RuntimeError("the database is gone")
        return screen(owner, state)

    lasting.register(BOT, "demo", render)
    yield drawn
    lasting.forget("demo")


def screen(owner: int, state: str) -> layout.Post:
    options = [discord.SelectOption(label=s, value=s) for s in ("a", "b", "boom")]
    return layout.Post(
        layout.card(
            layout.text(f"showing {state}"),
            layout.row(lasting.menu("demo", owner, "m", options)),
        ),
        layout.row(*lasting.pages("demo", owner, 0, 2, lambda p: f"page{p}")),
    )


async def test_a_click_draws_its_state_onto_the_message(demo):
    await press(screen(7, "a"), "Next", i := FakeInteraction(FakeUser(7)))
    assert demo == [(7, "page1")]
    assert i.deferred and layout_text(redrawn(i)).startswith("showing page1")
    assert i.original_edits[-1]["embed"] is None  # an old embed becomes the card

    await pick(redrawn(i), "b", i := FakeInteraction(FakeUser(7)))
    assert layout_text(redrawn(i)).startswith("showing b")


async def test_someone_else_gets_their_own_private_copy(demo):
    """The owner's post stays as it is; the clicker gets the page they
    pressed for, privately, with buttons that are theirs."""
    await press(screen(7, "a"), "Next", i := FakeInteraction(FakeUser(8)))
    assert i.defer_options == {"ephemeral": True, "thinking": True}
    assert demo == [(8, "page1")] and not i.original_edits
    [copy] = i.followups
    assert copy["ephemeral"] and layout_text(copy["view"]).startswith("showing page1")
    await press(copy["view"], "Next", mine := FakeInteraction(FakeUser(8)))
    assert demo[-1] == (8, "page1") and redrawn(mine)  # theirs now: drawn in place


async def test_a_second_copy_replaces_the_first(demo, monkeypatch):
    deleted = []

    async def delete(self):
        deleted.append(self.id)

    monkeypatch.setattr(FakeMessage, "delete", delete)
    await press(screen(7, "a"), "Next", first := FakeInteraction(FakeUser(8)))
    await press(screen(7, "a"), "Next", FakeInteraction(FakeUser(8)))
    assert len(deleted) == 1 and len(first.followups) == 1


async def test_a_copy_that_fails_to_draw_says_so(demo):
    await pick(screen(7, "a"), "boom", i := FakeInteraction(FakeUser(8)))
    assert lasting.BROKEN in i.followups[-1]["embed"].description


async def test_owner_0_means_anyone(demo):
    await press(screen(0, "a"), "Next", FakeInteraction(FakeUser(8)))
    assert demo == [(0, "page1")]


async def test_a_screen_that_fails_to_draw_says_so(demo):
    await pick(screen(7, "a"), "boom", i := FakeInteraction(FakeUser(7)))
    assert lasting.BROKEN in i.followups[-1]["embed"].description
    assert not i.original_edits


async def test_an_unregistered_screen_is_refused():
    await press(screen(7, "a"), "Next", i := FakeInteraction(FakeUser(7)))
    [refusal] = i.sent
    assert refusal["ephemeral"] and refusal["embed"].description == lasting.GONE


async def test_controls_are_rebuilt_from_their_ids():
    """What discord.py does with a click after a restart."""
    button = lasting.button("demo", 7, "n", "pi.t.fb.2", "Next", emoji="▶️")
    match = lasting.Press.__discord_ui_compiled_template__.fullmatch(button.custom_id)
    again = await lasting.Press.from_custom_id(None, button.item, match)
    assert (again.key, again.owner, again.state) == ("demo", 7, "pi.t.fb.2")
    assert again.item.label == "Next"

    menu = lasting.menu("demo", 7, "m", [discord.SelectOption(label="x", value="v.1")])
    match = lasting.Choose.__discord_ui_compiled_template__.fullmatch(menu.custom_id)
    again = await lasting.Choose.from_custom_id(None, menu.item, match)
    assert (again.key, again.owner) == ("demo", 7)


def test_controls_on_one_screen_never_share_an_id():
    """A greyed Previous and the open tab can draw the same state."""
    nav = lasting.pages("demo", 7, 0, 3, str)
    tab = lasting.tab("demo", 7, "t", "0", "Tab", None, True)
    ids = [c.custom_id for c in [*nav, tab]]
    assert len(set(ids)) == 3
    assert nav[0].item.disabled and not nav[1].item.disabled


def test_a_state_too_long_for_discord_is_refused():
    with pytest.raises(ValueError):
        lasting.button("demo", 2**63, "n", "x" * 80, "Next")


def unknown_interaction() -> discord.NotFound:
    response = type("R", (), {"status": 404, "reason": "Not Found"})()
    return discord.NotFound(response, {"code": 10062, "message": "Unknown interaction"})


async def test_a_click_answered_too_late_still_draws_onto_the_message(demo):
    from tests.fakes import FakeMessage

    late = FakeInteraction(FakeUser(7))
    late.message = FakeMessage(5)

    async def too_late(**kwargs):
        raise unknown_interaction()

    late.response.defer = too_late
    await press(screen(7, "a"), "Next", late)
    assert layout_text(late.message.edits[-1]["view"]).startswith("showing page1")
    assert not late.original_edits and not late.sent


async def test_clicks_on_one_message_draw_in_the_order_they_came():
    """A slow draw can't land after a newer quick one."""
    import asyncio

    from tests.fakes import FakeMessage

    gate, order = asyncio.Event(), []

    async def render(interaction, owner, state):
        if state == "slow":
            await gate.wait()
        order.append(state)
        return screen(owner, state)

    lasting.register(BOT, "order", render)
    try:
        message = FakeMessage(9)
        slow, quick = FakeInteraction(), FakeInteraction()
        slow.message = quick.message = message
        first = asyncio.create_task(lasting.redraw(slow, "order", 0, "slow"))
        await asyncio.sleep(0)
        second = asyncio.create_task(lasting.redraw(quick, "order", 0, "quick"))
        await asyncio.sleep(0)
        gate.set()
        await asyncio.gather(first, second)
        assert order == ["slow", "quick"]
        assert lasting._drawing == {}  # nothing kept once done
    finally:
        lasting.forget("order")


def test_a_page_from_a_state():
    assert layout.page_number("3") == 3
    assert layout.page_number("²") == layout.page_number("x") == 0


def test_a_state_ids_cant_hold_is_refused():
    """It would post fine but do nothing when pressed."""
    with pytest.raises(ValueError):
        lasting.button("demo", 1, "n", "1.2.0+hotfix", "Next")
    with pytest.raises(ValueError):
        lasting.menu("demo", 1, "m", [discord.SelectOption(label="x", value="a:b")])
