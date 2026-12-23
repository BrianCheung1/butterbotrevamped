"""Titles: bought in /shop, chosen in /equip, shown on /balance and boards."""

from types import SimpleNamespace

import discord
import pytest

from butterbot.features.economy import titles
from butterbot.features.economy.errors import InsufficientFunds, TitleOwned
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.economy.service import EconomyService
from butterbot.features.economy.views import TitleChooser, bank_card
from butterbot.features.stats.repository import StatsRepository
from butterbot.features.stats.views import _line
from butterbot.features.work import rules
from butterbot.features.work.repository import WorkRepository
from butterbot.features.work.rules import ItemStatus
from butterbot.features.work.service import WorkService
from butterbot.features.work.shop import EquipPickerView, status_text
from tests.fakes import FakeInteraction, layout_text, pick


@pytest.fixture
async def shop(db):
    economy = EconomyRepository(db)
    return WorkService(WorkRepository(db, economy)), economy


def test_titles_are_in_the_shop_cheapest_first():
    items = rules.items_in("title")
    assert [k for k, _ in items][0] == "title_hustler"
    prices = [d["price"] for _, d in items]
    assert prices == sorted(prices) and prices[-1] == 50_000_000


async def test_buying_a_title_shows_it_and_only_once(shop):
    service, economy = shop
    await economy.set_wallet(1, 1_500_000)
    await service.buy(1, "title_hustler")
    await service.buy(1, "title_big_shot")  # the newest one shows
    assert await economy.titles(1) == ({"hustler", "big_shot"}, "big_shot")
    with pytest.raises(TitleOwned):
        await service.buy(1, "title_hustler")
    assert await economy.wallet(1) == 250_000


async def test_a_title_needs_the_money(shop):
    service, economy = shop
    await economy.set_wallet(1, 1_000)
    with pytest.raises(InsufficientFunds):
        await service.buy(1, "title_hustler")
    assert await economy.titles(1) == (set(), None)


async def test_shop_page_shows_owned_and_shown(shop):
    service, economy = shop
    await economy.set_wallet(1, 2_000_000)
    await service.buy(1, "title_hustler")
    await service.buy(1, "title_big_shot")
    await economy.show_title(1, "hustler")
    state = await service.shop_state(1)
    assert rules.item_status("title_hustler", state) is ItemStatus.EQUIPPED
    assert rules.item_status("title_big_shot", state) is ItemStatus.OWNED
    text = status_text("title_hustler", state) + status_text("title_big_shot", state)
    assert "✅ Shown next to your name" in text
    assert "🎒 Owned • show it with `/equip` → Title" in text


async def test_picker_switches_or_hides_the_title(shop):
    service, economy = shop
    await economy.set_wallet(1, 300_000)
    await service.buy(1, "title_hustler")
    owned, shown = await economy.titles(1)
    title = TitleChooser(EconomyService(economy, None), 1, owned, shown)
    picker = EquipPickerView(service, 1, await service.shop_state(1), title, "title")
    await picker.open(FakeInteraction(), ephemeral=True)
    assert "**🥉 Hustler** shows next to your name." in layout_text(picker)
    [menu] = [c for c in picker.walk_children() if isinstance(c, discord.ui.Select)]
    assert [o.value for o in menu.options] == ["hustler", "none"]

    await pick(picker, "none", FakeInteraction())
    assert await economy.titles(1) == ({"hustler"}, None)
    assert "Title hidden" in layout_text(picker)
    assert "No title shows next to your name." in layout_text(picker)

    await pick(picker, "hustler", FakeInteraction())  # still open: pick again
    assert await economy.titles(1) == ({"hustler"}, "hustler")
    assert "**🥉 Hustler** now shows next to your name." in layout_text(picker)


async def test_title_shows_on_balance_and_leaderboards(shop, db):
    service, economy = shop
    await economy.set_wallet(1, 400_000)
    await service.buy(1, "title_hustler")
    profile = await EconomyService(economy, None).profile(1)
    user = SimpleNamespace(
        display_name="Tester", display_avatar=SimpleNamespace(url="https://a.png")
    )
    card = bank_card(user, profile.wallet, profile.bank, profile=profile)
    assert "Balance • Tester\n**🥉 Hustler**" in layout_text(card)

    [row] = await StatsRepository(db).leaderboard("balance")
    assert row["title"] == "hustler"
    assert _line(1, "Tester", "balance", row) == "🥇 Tester 🥉 — **$150,000**"


def test_unknown_title_keys_are_ignored():
    assert titles.title("nope") is None
    assert titles.from_shop_key("pickaxe_wooden") is None
