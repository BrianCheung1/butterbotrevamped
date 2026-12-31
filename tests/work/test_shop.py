"""The /shop screen: item statuses, the embed and the dropdowns."""

import discord
import pytest

from butterbot.features.work import rules
from butterbot.features.work.rules import ItemStatus, ShopState
from butterbot.features.work.shop import EquipPickerView, ShopView
from tests.fakes import items, layout_text


def state(**changes) -> ShopState:
    base = dict(
        wallet=100_000,
        bank_level=1,
        levels={"mining_level": 10, "fishing_level": 1},
        owned=frozenset(),
        equipped=frozenset(),
    )
    return ShopState(**{**base, **changes})


@pytest.mark.parametrize(
    ("key", "changes", "status"),
    [
        ("pickaxe_wooden", {}, ItemStatus.BUY),
        ("pickaxe_wooden", {"wallet": 10}, ItemStatus.TOO_POOR),
        ("pickaxe_stone", {}, ItemStatus.LOCKED),  # needs mining 20
        ("fishingrod_wooden", {}, ItemStatus.LOCKED),
        ("pickaxe_wooden", {"owned": frozenset({"pickaxe_wooden"})}, ItemStatus.OWNED),
        (
            "pickaxe_wooden",
            {"equipped": frozenset({"pickaxe_wooden"})},
            ItemStatus.EQUIPPED,
        ),
        ("bank_upgrade", {}, ItemStatus.TOO_POOR),  # 250k
        ("bank_upgrade", {"wallet": 250_000}, ItemStatus.BUY),
        ("bank_upgrade", {"wallet": 10**15, "bank_level": 30}, ItemStatus.MAXED),
    ],
)
def test_item_status(key, changes, status):
    assert rules.item_status(key, state(**changes)) is status


def test_bank_page_says_what_an_upgrade_earns_back():
    text = shop_text(state(bank_level=2), "bank")
    assert "level **2**: $2,000,000 of space" in text
    assert "Level 3: **$4,000,000**" in text
    assert "**$10,000** more interest a night" in text
    assert "**50 days**" in text


def test_every_item_is_in_a_category():
    keys = {
        key for category in rules.SHOP_CATEGORIES for key, _ in rules.items_in(category)
    }
    assert keys == {key for key, _ in rules.all_items()}


def shop_text(s: ShopState, category: str) -> str:
    view = ShopView(None, discord.Object(1), s, category)
    view.redraw()
    return layout_text(view)


def test_the_shop_lists_the_category_with_statuses():
    text = shop_text(state(), "pickaxe")
    assert text.startswith("## 🛒 Shop • ⛏️ Pickaxes")
    assert "Wooden Pickaxe" in text
    assert "🔒 Mining level 20" in text
    assert "-# Wallet $100,000" in text


async def test_each_item_has_a_button_and_only_affordable_ones_work():
    view = ShopView(
        None, discord.Object(1), state(owned=frozenset({"pickaxe_iron"})), "pickaxe"
    )
    view.redraw()
    [menu] = [i for i in items(view) if isinstance(i, discord.ui.Select)]
    assert [o.value for o in menu.options] == ["overview", *rules.SHOP_CATEGORIES]
    labels = {key: (b.label, b.disabled) for key, b in view.buttons.items()}
    assert labels["pickaxe_wooden"] == ("Buy", False)
    assert labels["pickaxe_iron"] == ("Owned", True)
    assert labels["pickaxe_stone"] == ("Locked", True)
    poor = ShopView(None, discord.Object(1), state(wallet=0), "pickaxe")
    poor.redraw()
    assert poor.buttons["pickaxe_wooden"].disabled


async def test_equip_picker_marks_tools_you_cant_use_yet():
    s = state(owned=frozenset({"pickaxe_wooden", "pickaxe_iron"}))
    view = EquipPickerView(None, 1, s)
    view.redraw()
    [menu] = [c for c in view.walk_children() if isinstance(c, discord.ui.Select)]
    options = {o.value: o for o in menu.options}
    assert str(options["pickaxe_iron"].emoji) == "🔒"
    assert options["pickaxe_wooden"].description == "+25% mining pay"
