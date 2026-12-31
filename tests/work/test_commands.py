"""/mine, /fish, the work-again button with its captcha, /shop and /equip, run
end to end against a test database."""

import pytest
from discord import app_commands

from butterbot.features.work import rules
from butterbot.features.work.cog import Work
from butterbot.features.work.views import WorkAgainView
from tests.fakes import (
    FakeBot,
    FakeInteraction,
    assert_books_balance,
    items,
    layout_text,
    pick,
    press,
    refused,
    set_stat,
)

AGAIN = "Mine Again"  # the work-again button's label for /mine


@pytest.fixture
async def bot(db):
    bot = FakeBot(db)
    await bot.economy.repo.set_wallet(1, 0)
    return bot


@pytest.fixture
def cog(bot):
    return Work(bot)


async def mine(cog) -> tuple[FakeInteraction, WorkAgainView]:
    await cog.mine.callback(cog, i := FakeInteraction())
    return i, i.followups[0]["view"]


# ---------------- /mine and /fish ----------------


async def test_mining_pays_publicly_and_opens_a_session(cog, bot):
    i, view = await mine(cog)
    assert i.deferred and not i.followups[0].get("ephemeral")
    assert isinstance(view, WorkAgainView)
    assert await bot.wallet(1) > 0
    await assert_books_balance(bot, 1)


async def test_work_points_to_daily_only_while_it_is_ready(cog, bot):
    i, _ = await mine(cog)
    assert "/daily is ready too" in i.followups[0]["embed"].description
    await bot.economy.claim_daily(1)
    cog.sessions.open[rules.WorkType.MINING].clear()
    await cog.fish.callback(cog, again := FakeInteraction())
    assert "/daily" not in again.followups[0]["embed"].description


async def test_fishing_ends_the_mining_session_one_at_a_time(cog, bot):
    _, mining = await mine(cog)
    await cog.fish.callback(cog, i := FakeInteraction())
    assert mining.is_finished() and i.followups  # fishing started
    assert "switched to `/fish`" in mining.message.edits[-1]["embed"].description
    assert cog.sessions.working(1).kind is rules.WorkType.FISHING
    assert not cog.sessions.open[rules.WorkType.MINING]


async def test_no_switching_while_a_check_waits(cog, bot):
    _, mining = await mine(cog)
    await captcha(mining)
    paid = await bot.wallet(1)
    await cog.fish.callback(cog, i := FakeInteraction())
    [reply] = i.sent
    assert reply["ephemeral"] and "Answer the check" in layout_text(reply["view"])
    assert not mining.is_finished() and await bot.wallet(1) == paid


async def test_a_second_session_points_to_the_first(cog, bot):
    await mine(cog)
    paid = await bot.wallet(1)
    await cog.mine.callback(cog, i := FakeInteraction())
    [reply] = i.sent
    assert reply["ephemeral"] and "already mining" in layout_text(reply["view"])
    jump = next(c for c in items(reply["view"]) if getattr(c, "url", None))
    assert jump.label == "Jump to session" and not jump.disabled
    assert await bot.wallet(1) == paid


async def test_a_level_up_is_private_and_comes_after_the_result(cog, db):
    await set_stat(db, 1, "fishing_xp", rules.xp_for_level(2) - 1)
    await cog.fish.callback(cog, i := FakeInteraction())
    result, level_up = i.followups
    assert not result.get("ephemeral") and level_up["ephemeral"]


# ---------------- Work again and the captcha ----------------


async def test_work_again_pays_but_ignores_double_clicks(cog, bot):
    _, view = await mine(cog)
    first = await bot.wallet(1)
    await press(view, AGAIN, FakeInteraction())
    second = await bot.wallet(1)
    assert second > first
    await press(view, AGAIN, FakeInteraction())  # too soon after the last click
    assert await bot.wallet(1) == second
    await assert_books_balance(bot, 1)


async def captcha(view) -> str:
    view.clicks = view.threshold - 1
    view.last_click = 0
    await press(view, AGAIN, i := FakeInteraction())
    assert view.correct_color and i.original_edits[-1]["view"] is view
    return view.correct_color


async def test_the_right_colour_lets_you_keep_working(cog):
    _, view = await mine(cog)
    await press(view, await captcha(view), FakeInteraction())
    assert view.correct_color is None and not view.work_btn.disabled


async def test_right_answers_space_captchas_out_across_sessions(cog):
    _, view = await mine(cog)
    await press(view, await captcha(view), FakeInteraction())
    assert 30 <= view.threshold <= 40
    await press(view, await captcha(view), FakeInteraction())
    assert 40 <= view.threshold <= 50
    view._close()  # the session ends; the next one keeps the spacing
    _, fresh = await mine(cog)
    assert 40 <= fresh.threshold <= 50


async def test_a_wrong_or_unanswered_captcha_brings_them_back_to_20_30(cog):
    _, view = await mine(cog)
    await press(view, await captcha(view), FakeInteraction())
    await captcha(view)
    await view.on_timeout()  # left unanswered
    _, view = await mine(cog)
    assert 20 <= view.threshold <= 30
    await press(view, await captcha(view), FakeInteraction())
    right = await captcha(view)
    wrong = next(c for c, _ in WorkAgainView.COLORS if c != right)
    await press(view, wrong, FakeInteraction())
    assert cog.sessions.passed.get(1) is None


async def test_the_wrong_colour_ends_the_session_with_a_cooldown(cog, bot):
    _, view = await mine(cog)
    right = await captcha(view)
    wrong = next(c for c, _ in WorkAgainView.COLORS if c != right)
    await press(view, wrong, FakeInteraction())
    assert view.is_finished()
    paid = await bot.wallet(1)
    await cog.mine.callback(cog, i := FakeInteraction())
    [reply] = i.sent
    assert reply["ephemeral"] and "cooldown" in reply["embed"].title.lower()
    assert await bot.wallet(1) == paid


# ---------------- /shop and /equip ----------------


def choice(key: str) -> app_commands.Choice[str]:
    return app_commands.Choice(name=key, value=key)


async def test_buying_a_bank_upgrade_is_public_and_recorded(cog, bot):
    await bot.economy.repo.set_wallet(1, 300_000)
    await cog.shop.callback(cog, i := FakeInteraction(), choice("bank_upgrade"))
    [receipt] = i.followups
    assert not receipt.get("ephemeral")
    assert (await bot.economy.bank(1)).level == 2
    await assert_books_balance(bot, 1)


async def test_a_tool_above_your_level_is_refused_privately(cog, bot):
    await bot.economy.repo.set_wallet(1, 300_000)
    i = FakeInteraction()
    await refused(cog, i, cog.shop.callback(cog, i, choice("pickaxe_wooden")))
    assert i.original_deleted  # the public "thinking..." doesn't stay
    assert await bot.wallet(1) == 300_000


async def test_no_shopping_during_blackjack(cog, bot):
    bot.active_blackjack_players.add(1)
    await cog.shop.callback(cog, i := FakeInteraction(), None)
    [refusal] = i.sent
    assert refusal["ephemeral"] and not i.deferred


async def test_equip_with_nothing_to_equip_says_where_to_buy(cog):
    await cog.equip.callback(cog, i := FakeInteraction(), None)
    [reply] = i.sent
    text = layout_text(reply["view"])
    assert reply["ephemeral"] and "You have no tools yet. Buy one in /shop." in text
    await press(reply["view"], "Title", FakeInteraction())
    assert "You don't own a title yet" in layout_text(reply["view"])


async def test_equip_opens_on_the_title_tab_with_only_titles(cog, bot):
    await bot.economy.repo.set_wallet(1, 300_000)
    await bot.work.buy(1, "title_hustler")
    await cog.equip.callback(cog, i := FakeInteraction(), None)
    view = i.sent[0]["view"]
    assert "🏷️ Your title" in layout_text(view)
    await pick(view, "none", FakeInteraction())
    assert (await bot.economy.repo.titles(1))[1] is None
    assert "Title hidden" in layout_text(view)


# ---------------- The /shop panel ----------------


async def open_shop(cog, bot, db, page: str = "pickaxe"):
    await set_stat(db, 1, "mining_level", 10)
    await bot.economy.repo.set_wallet(1, 400_000)
    await cog.shop.callback(cog, i := FakeInteraction(), None)
    shop = i.followups[0]["view"]
    assert shop.category == "overview"  # the shop opens on every category
    await pick(shop, page, FakeInteraction())
    return shop


async def test_the_shop_opens_on_an_overview_of_its_categories(cog, bot, db):
    await set_stat(db, 1, "mining_level", 10)
    await bot.economy.repo.set_wallet(1, 400_000)
    await cog.shop.callback(cog, i := FakeInteraction(), None)
    shop = i.followups[0]["view"]
    text = layout_text(shop)
    assert text.startswith("## 🛒 Shop\n")
    assert "**Pickaxes**" in text and "**Titles**" in text
    assert "-# 1 to buy • 6 locked" in text  # pickaxes at mining level 10
    await press(shop, "Open", o := FakeInteraction())  # the first: pickaxes
    assert o.edits[0]["view"] is shop and shop.category == "pickaxe"
    assert "pickaxe_wooden" in shop.buttons
    await pick(shop, "overview", FakeInteraction())
    assert shop.buttons == {} and "**Titles**" in layout_text(shop)


async def test_a_cheap_tool_buys_at_once_and_offers_equip(cog, bot, db):
    shop = await open_shop(cog, bot, db)
    await shop.buttons["pickaxe_wooden"].callback(i := FakeInteraction())
    assert i.edits[0]["view"] is shop  # the panel redraws with the new wallet
    assert "Wallet $325,000" in layout_text(shop)
    [receipt] = i.followups
    assert not receipt.get("ephemeral")
    assert await bot.wallet(1) == 400_000 - 75_000
    await press(receipt["view"], "Equip now", e := FakeInteraction())
    assert (await bot.work.repo.equipped(1))["pickaxe"] == "pickaxe_wooden"
    assert e.followups[0]["ephemeral"]
    await assert_books_balance(bot, 1)


async def test_a_big_purchase_waits_for_confirm(cog, bot, db):
    shop = await open_shop(cog, bot, db, "bank")
    await shop.buttons["bank_upgrade"].callback(FakeInteraction())
    assert await bot.wallet(1) == 400_000  # nothing taken yet
    assert "Buy Bank Upgrade for" in layout_text(shop)
    assert shop.buttons["bank_upgrade"].disabled  # one purchase at a time
    await press(shop, "Confirm", FakeInteraction())
    assert (await bot.economy.bank(1)).level == 2
    await assert_books_balance(bot, 1)


async def test_cancel_buys_nothing(cog, bot, db):
    shop = await open_shop(cog, bot, db, "bank")
    await shop.buttons["bank_upgrade"].callback(FakeInteraction())
    await press(shop, "Cancel", i := FakeInteraction())
    assert i.edits and await bot.wallet(1) == 400_000
    assert not shop.buttons["bank_upgrade"].disabled  # can buy again
    await pick(shop, "pickaxe", FakeInteraction())  # the category menu is back


async def test_a_refusal_keeps_the_shop_open(cog, bot, db):
    shop = await open_shop(cog, bot, db, "bank")
    await shop.buttons["bank_upgrade"].callback(FakeInteraction())
    bot.active_blackjack_players.add(1)  # started a game while confirming
    await press(shop, "Confirm", i := FakeInteraction())
    assert i.edits  # the panel redrew
    [refusal] = i.followups
    assert refusal["ephemeral"] and not i.original_deleted
    assert await bot.wallet(1) == 400_000


async def test_equip_picker_equips_what_you_pick(cog, bot, db):
    shop = await open_shop(cog, bot, db)
    await shop.buttons["pickaxe_wooden"].callback(FakeInteraction())
    await cog.equip.callback(cog, i := FakeInteraction(), None)
    [menu] = i.sent
    assert menu["ephemeral"]
    await pick(menu["view"], "pickaxe_wooden", FakeInteraction())
    assert (await bot.work.repo.equipped(1))["pickaxe"] == "pickaxe_wooden"
    text = layout_text(menu["view"])  # the picker stays open, showing the change
    assert "Pickaxe: **Wooden Pickaxe**" in text
    assert "**Wooden Pickaxe** is now your pickaxe." in text
    assert "Every tool you own is equipped." in text


async def test_a_double_click_buys_once(cog, bot, db):
    import asyncio

    shop = await open_shop(cog, bot, db, "bank")
    await bot.economy.repo.set_wallet(1, 10_000_000)
    original = shop.service.buy

    async def slow_buy(*args):
        await asyncio.sleep(0.01)  # both clicks arrive while the first buys
        return await original(*args)

    shop.service.buy = slow_buy
    shop.pending = None
    first, second = FakeInteraction(), FakeInteraction()
    await asyncio.gather(
        shop._buy(first, "bank_upgrade"), shop._buy(second, "bank_upgrade")
    )
    assert (await bot.economy.bank(1)).level == 2  # one upgrade, not two
    assert "one at a time" in second.sent[0]["embed"].description
    await assert_books_balance(bot, 1)


async def test_equip_offers_and_equips_titles_too(cog, bot, db):
    await bot.economy.repo.set_wallet(1, 300_000)
    await bot.work.buy(1, "title_hustler")
    choices = await cog.item_autocomplete(FakeInteraction(), "")
    assert [(c.name, c.value) for c in choices] == [
        ("🥉 Hustler (title)", "title:hustler"),
        ("🚫 No title", "title:none"),
    ]
    await cog.equip.callback(cog, i := FakeInteraction(), "title:hustler")
    assert "**🥉 Hustler** now shows" in i.sent[0]["embed"].description
    assert (await bot.economy.repo.titles(1))[1] == "hustler"
    await cog.equip.callback(cog, FakeInteraction(), "no title")  # typed
    assert (await bot.economy.repo.titles(1))[1] is None
    i = FakeInteraction()
    await refused(cog, i, cog.equip.callback(cog, i, "Tycoon"))  # not owned
    assert (await bot.economy.repo.titles(1))[1] is None
