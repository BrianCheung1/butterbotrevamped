"""The remove checklist: menus of 25, ticks kept across menus, Remove."""

import discord

from butterbot.core.checklist import Entry, RemoveChecklist
from tests.fakes import FakeInteraction, items, layout_text, pick_many, press


def menus(panel):
    return [c for c in items(panel) if isinstance(c, discord.ui.Select)]


async def test_ticks_in_two_menus_are_removed_together():
    asked = []

    async def remove(keys):
        asked.append(keys)
        return keys[:-1]  # the last one was gone already

    entries = [Entry(f"p{i:02}", f"p{i:02}", "Gold 1") for i in range(30)]
    panel = RemoveChecklist(1, "Remove", entries, remove)
    panel.redraw()
    assert [len(m.options) for m in menus(panel)] == [25, 5]
    assert [m.placeholder for m in menus(panel)] == ["Players P–P"] * 2
    await pick_many(panel, ["p00", "p01"], FakeInteraction())
    await pick_many(panel, ["p29"], FakeInteraction())
    await pick_many(panel, ["p01"], FakeInteraction())  # p00 unticked again
    assert panel.ticked == {"p01", "p29"}
    await press(panel, "Remove 2 players", FakeInteraction())
    assert asked == [["p01", "p29"]]
    assert "✅ Removed **1 player**: p01" in layout_text(panel)
    assert len(panel.entries) == 29  # p29 stays listed: it wasn't removed


async def test_remove_is_grey_until_something_is_ticked():
    async def remove(keys):
        return keys

    panel = RemoveChecklist(1, "Remove", [Entry("a", "a")], remove)
    panel.redraw()
    [button] = [c for c in items(panel) if isinstance(c, discord.ui.Button)]
    assert button.disabled and button.label == "Remove"
