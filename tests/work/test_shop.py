"""The /shop screen: item statuses, the embed and the dropdowns."""

import discord
import pytest

from butterbot.features.work import rules
from butterbot.features.work.rules import ItemStatus, ShopState
from butterbot.features.work.shop import EquipPickerView, ShopView, shop_embed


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
    embed = shop_embed(state(bank_level=2), "bank")
    assert "level **2**: $2,000,000 of space" in embed.description
    assert "Level 3: **$4,000,000**" in embed.description
    assert "**$10,000** more interest a day" in embed.description
    assert "**50 days**" in embed.description


def test_every_item_is_in_a_category():
    keys = {
        key for category in rules.SHOP_CATEGORIES for key, _ in rules.items_in(category)
    }
    assert keys == {key for key, _ in rules.all_items()}


def test_shop_embed_lists_the_category_with_statuses():
    embed = shop_embed(state(), "pickaxe")
    assert "Pickaxes" in embed.title
    assert "Wooden Pickaxe" in embed.description
    assert "🔒 Mining level 20" in embed.description
    assert "$100,000" in embed.footer.text


async def test_shop_view_offers_only_what_you_can_buy():
    view = ShopView(None, discord.Object(1), state(), "pickaxe")
    categories, buy = view.children
    assert [o.value for o in categories.options] == list(rules.SHOP_CATEGORIES)
    assert [o.value for o in buy.options] == ["pickaxe_wooden"]


async def test_shop_view_with_nothing_to_buy_disables_the_buy_menu():
    view = ShopView(None, discord.Object(1), state(wallet=0), "pickaxe")
    assert view.children[1].disabled


async def test_equip_picker_marks_tools_you_cant_use_yet():
    s = state(owned=frozenset({"pickaxe_wooden", "pickaxe_iron"}))
    view = EquipPickerView(None, 1, s)
    options = {o.value: o for o in view.children[0].options}
    assert str(options["pickaxe_iron"].emoji) == "🔒"
    assert options["pickaxe_wooden"].description == "+25% mining pay"
