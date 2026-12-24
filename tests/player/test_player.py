"""/player: the owner's fixes, their undo, and the panel that runs them."""

from datetime import UTC, datetime
from types import SimpleNamespace

import discord
import pytest

from butterbot.core import embeds
from butterbot.features.economy.ledger import BANK, WALLET, Reason
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.gambling.repository import GamblingRepository
from butterbot.features.player.repository import PlayerRepository
from butterbot.features.player.rules import BadInput, new_amount
from butterbot.features.player.service import PlayerService, fixable_items
from butterbot.features.player.views import PlayerPanel, money_items, overview_items
from butterbot.features.work import rules as work_rules
from tests.fakes import (
    DmUser,
    FakeBot,
    FakeInteraction,
    FakeUser,
    choose,
    fill,
    labels,
    layout_text,
    pick,
    press,
    tick,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
OWNER = 99


@pytest.fixture
async def economy(db):
    return EconomyRepository(db)


@pytest.fixture
async def service(db, economy):
    return PlayerService(PlayerRepository(db, economy), clock=lambda: NOW)


async def wallet_and_bank(economy, user_id=1):
    return await economy.wallet(user_id), (await economy.bank(user_id)).balance


def test_amounts_add_take_or_set():
    assert new_amount("+5k", 100) == 5_100
    assert new_amount("-50", 100) == 50
    assert new_amount("1m", 100) == 1_000_000
    for bad in ("abc", "-101", "+", ""):
        with pytest.raises(BadInput):
            new_amount(bad, 100)


async def test_wallet_fix_is_in_the_ledger_and_undoes(service, economy):
    await economy.set_wallet(1, 1_000)
    fix = await service.money(1, WALLET, "+5k", OWNER, "Refund for a bug")
    assert (fix.before, fix.after) == ("$1,000", "$6,000")
    assert await economy.wallet(1) == 1_000  # only a preview so far
    undo = await fix.run()
    assert await economy.wallet(1) == 6_000
    (row, *_) = await economy.history(1)
    assert (row.reason, row.change, row.other_id, row.note) == (
        Reason.ADMIN,
        5_000,
        OWNER,
        "Refund for a bug",
    )
    await undo()
    assert await economy.wallet(1) == 1_000


async def test_setting_keeps_what_the_player_earns_meanwhile(service, economy, db):
    await economy.set_wallet(1, 100)
    fix = await service.money(1, WALLET, "1000", OWNER, "Set it")
    async with db.transaction():
        await economy.credit_wallet(1, 50, Reason.DAILY)
    await fix.run()
    assert await economy.wallet(1) == 1_050


async def test_bank_fix_and_the_ledger_still_adds_up(service, economy, db):
    await economy.set_wallet(1, 500)
    await economy.deposit(1, 200)
    await (await service.money(1, BANK, "-150", OWNER, "Took back an exploit")).run()
    assert await wallet_and_bank(economy) == (300, 50)
    async with db.connection.execute(
        "SELECT account, SUM(change) FROM money_ledger WHERE user_id = 1 "
        "GROUP BY account"
    ) as cursor:
        assert dict(await cursor.fetchall()) == {WALLET: 300, BANK: 50}


async def test_a_reason_is_required(service, economy):
    await economy.set_wallet(1, 100)
    with pytest.raises(BadInput):
        await service.money(1, WALLET, "+5", OWNER, "  ")


async def test_bank_level_streak_and_work_level_undo(service, economy):
    await economy.set_wallet(1, 0)
    undo_bank = await (await service.bank_level(1, "4", OWNER, "Upgrade lost")).run()
    assert (await economy.bank(1)).level == 4
    undo_streak = await (await service.streak(1, "12", OWNER, "Outage")).run()
    assert (await economy.daily_state(1)).streak == 12
    assert await economy.best_streak(1) == 12
    fix = await service.work_level(1, "mining", "10", OWNER, "Level bug")
    undo_level = await fix.run()
    mining = (await service.state(1)).work["mining"]
    assert (mining.level, mining.xp) == (10, work_rules.xp_for_level(10))

    for undo in (undo_bank, undo_streak, undo_level):
        await undo()
    state = await service.state(1)
    assert (state.bank.level, state.streak, state.best_streak) == (1, 0, 0)
    assert state.work["mining"].level == 1


async def test_taking_an_equipped_tool_unequips_it_and_undo_puts_it_back(
    service, economy, db
):
    await economy.set_wallet(1, 0)
    await db.connection.execute(
        "UPDATE user_equipped_tools SET pickaxe = 'pickaxe_iron' WHERE user_id = 1"
    )
    await db.connection.commit()
    fix = await service.toggle_item(1, "pickaxe_iron", OWNER, "Wrongly given")
    assert fix.title == "Take away an item"
    undo = await fix.run()
    state = await service.state(1)
    assert "pickaxe_iron" not in state.tools and state.equipped["pickaxe"] is None
    await undo()
    assert (await service.state(1)).equipped["pickaxe"] == "pickaxe_iron"


async def test_giving_a_title_and_undoing_it(service, economy):
    await economy.set_wallet(1, 0)
    undo = await (await service.toggle_item(1, "title_mogul", OWNER, "Prize")).run()
    assert (await service.state(1)).titles == ["mogul"]
    await undo()
    assert (await service.state(1)).titles == []


async def test_clearing_steal_cooldowns(service, economy, db):
    await economy.set_wallet(1, 0)
    with pytest.raises(BadInput):  # nothing to clear
        await service.clear_cooldowns(1, OWNER, "Stuck")
    await db.connection.execute(
        "UPDATE user_steal_stats SET last_stole_from_other_at = '2026-01-01 11:00:00' "
        "WHERE user_id = 1"
    )
    await db.connection.commit()
    undo = await (await service.clear_cooldowns(1, OWNER, "Stuck")).run()
    assert (await service.state(1)).last_stole is None
    await undo()
    assert (await service.state(1)).last_stole is not None


async def test_refunding_a_stuck_bet(service, economy, db):
    await economy.set_wallet(1, 1_000)
    bet_id, _ = await GamblingRepository(db, economy).place_bet(1, "blackjack", 400)
    fix = await service.refund_bet(1, bet_id, OWNER, "Bot restarted mid-game")
    assert await fix.run() is None  # can't be undone
    assert await economy.wallet(1) == 1_000
    assert (await service.state(1)).open_bets == []
    with pytest.raises(BadInput):
        await service.refund_bet(1, bet_id, OWNER, "Again")


async def test_overview_and_money_screens_build(service, economy):
    await economy.set_wallet(1, 1_000)
    await economy.transfer(1, 2, 250)
    user = FakeUser(1)
    overview = layout_text(overview_items(user, await service.state(1), NOW))
    assert "**Wallet** $750" in overview
    money = layout_text(money_items(user, await service.history(1)))
    assert "Gift" in money and "<@2>" in money


def button(view, label: str):
    return next(c for c in view.walk_children() if getattr(c, "label", None) == label)


def button_labels(view) -> list:
    return [getattr(c, "label", None) for c in view.walk_children()]


async def test_the_panel_previews_confirms_logs_and_undoes(service, economy):
    await economy.set_wallet(1, 1_000)
    logged = []

    async def post_log(embed):
        logged.append(embed)

    panel = PlayerPanel(
        service, FakeUser(1), OWNER, {}, post_log, FakeInteraction(FakeUser(OWNER))
    )
    await panel.load()
    panel.redraw()
    owner = FakeUser(OWNER)

    await button(panel, "Fix").callback(FakeInteraction(owner))
    opened = FakeInteraction(owner)
    await button(panel, "Wallet").callback(opened)
    modal = opened.modals[0]
    modal.answer._value, modal.reason._value = "+500", "Refund"
    shown = FakeInteraction(owner)
    await modal.on_submit(shown)
    assert "## 🛠️ Adjust wallet?" in layout_text(panel)
    assert "**Before** $1,000\n**After** $1,500" in layout_text(panel)
    assert await economy.wallet(1) == 1_000  # not until confirmed

    await button(panel, "Confirm").callback(FakeInteraction(owner))
    assert await economy.wallet(1) == 1_500
    assert logged[-1].title == "🛠️ Player fix: Adjust wallet"

    await button(panel, "Undo").callback(FakeInteraction(owner))
    assert await economy.wallet(1) == 1_000
    assert logged[-1].title == "↩️ Undone: Adjust wallet"


async def test_a_bad_amount_shows_on_the_panel(service, economy):
    await economy.set_wallet(1, 100)
    panel = PlayerPanel(
        service, FakeUser(1), OWNER, {}, None, FakeInteraction(FakeUser(OWNER))
    )
    await panel.load()
    i = FakeInteraction(FakeUser(OWNER))
    await panel.preview(i, lambda: service.money(1, WALLET, "lots", OWNER, "A reason"))
    assert "isn't an amount" in layout_text(panel)


async def test_someone_else_cant_use_the_panel(service):
    panel = PlayerPanel(
        service, FakeUser(1), OWNER, {}, None, FakeInteraction(FakeUser(OWNER))
    )
    stranger = FakeInteraction(FakeUser(5))
    assert not await panel.interaction_check(stranger)


# ---------------- /player ----------------


async def test_player_opens_the_panel_with_work_and_games_tabs(db):
    from butterbot.features.player.cog import Player

    bot = FakeBot(db)
    logged = []
    bot.get_cog = lambda name: (
        SimpleNamespace(post=_append(logged)) if name == "ErrorLog" else None
    )
    cog = Player(bot)
    await cog.player.callback(cog, i := FakeInteraction(FakeUser(OWNER)), FakeUser(1))
    [reply] = i.sent
    panel = reply["view"]
    assert reply["ephemeral"] and layout_text(panel).startswith(
        "## 👤 Tester\n-# Player\n<@1> • `1`"
    )
    await button(panel, "Work").callback(FakeInteraction(FakeUser(OWNER)))
    assert panel.tab == "work" and panel.subpages
    await button(panel, "Games").callback(FakeInteraction(FakeUser(OWNER)))
    first = layout_text(panel)
    # Games has three /stats pages: a menu in the card picks one.
    [menu] = [c for c in panel.walk_children() if isinstance(c, discord.ui.Select)]
    assert len(menu.options) == 3
    await pick(panel, "2", FakeInteraction(FakeUser(OWNER)))
    assert panel.subpage == 2 and layout_text(panel) != first

    await cog._post_log(embeds.info("🛠️ Player fix"))
    assert [e.title for e in logged] == ["🛠️ Player fix"]


def _append(into: list):
    async def post(embed):
        into.append(embed)

    return post


# ---------------- The Items and Refund bet forms ----------------


async def open_fix(service, user_id=1, target=None):
    panel = PlayerPanel(
        service,
        target or FakeUser(user_id),
        OWNER,
        {},
        _append([]),
        FakeInteraction(FakeUser(OWNER)),
    )
    await panel.load()
    panel.redraw()
    await press(panel, "Fix", FakeInteraction(FakeUser(OWNER)))
    return panel


async def open_form(panel, label: str):
    opened = FakeInteraction(FakeUser(OWNER))
    await press(panel, label, opened)
    [modal] = opened.modals
    return modal


async def submit_and_confirm(modal, panel, reason: str) -> FakeInteraction:
    fill(modal, "reason", reason)
    await modal.on_submit(FakeInteraction(FakeUser(OWNER)))
    assert panel.pending is not None
    done = FakeInteraction(FakeUser(OWNER))
    await press(panel, "Confirm", done)
    return done


def test_every_fixable_item_fits_in_one_menu():
    assert len(fixable_items()) <= 25  # Discord's limit; the menu shows 25


async def test_items_form_gives_and_takes_tools_and_titles(service, economy):
    await economy.set_wallet(1, 0)
    await (await service.toggle_item(1, "title_mogul", OWNER, "Prize")).run()
    panel = await open_fix(service)

    modal = await open_form(panel, "Items")
    assert modal.title == "Give or take an item"
    assert isinstance(modal.answer, discord.ui.Select)  # picked, not typed
    assert list(labels(modal)) == ["Item", "Reason", "DM the player about it"]
    options = {o.value: o for o in modal.answer.options}
    assert list(options) == fixable_items()
    assert options["title_mogul"].description == "Owned: pick to take it away"
    assert options["pickaxe_gold"].description == "Not owned: pick to give it"
    assert str(options["pickaxe_gold"].emoji) == "➕"

    choose(modal, "answer", "pickaxe_gold")
    await submit_and_confirm(modal, panel, "Lost in a bug")
    assert "pickaxe_gold" in (await service.state(1)).tools
    assert panel.pending is None and panel.tab == "overview"

    await press(panel, "Fix", FakeInteraction(FakeUser(OWNER)))
    modal = await open_form(panel, "Items")
    choose(modal, "answer", "title_mogul")
    await submit_and_confirm(modal, panel, "Given by mistake")
    assert (await service.state(1)).titles == []

    await press(panel, "Undo", FakeInteraction(FakeUser(OWNER)))
    assert (await service.state(1)).titles == ["mogul"]


async def test_cancel_leaves_a_fix_unmade(service, economy):
    await economy.set_wallet(1, 0)
    panel = await open_fix(service)
    modal = await open_form(panel, "Items")
    choose(modal, "answer", "pickaxe_gold")
    fill(modal, "reason", "Testing")
    await modal.on_submit(FakeInteraction(FakeUser(OWNER)))
    await press(panel, "Cancel", FakeInteraction(FakeUser(OWNER)))
    assert panel.pending is None
    assert (await service.state(1)).tools == []


async def test_refund_bet_form(service, economy, db):
    await economy.set_wallet(1, 1_000)
    panel = await open_fix(service)

    nothing = FakeInteraction(FakeUser(OWNER))
    await press(panel, "Refund bet", nothing)  # no open bets: stays on Fix
    assert not nothing.modals and panel.pending is None
    assert "They have no open bets." in layout_text(panel)

    bet_id, _ = await GamblingRepository(db, economy).place_bet(1, "blackjack", 400)
    modal = await open_form(panel, "Refund bet")
    assert modal.title == "Refund a stuck bet"
    [option] = modal.answer.options
    assert (option.label, option.value) == ("$400 on blackjack", str(bet_id))

    choose(modal, "answer", str(bet_id))
    await submit_and_confirm(modal, panel, "Bot restarted mid-game")
    assert await economy.wallet(1) == 1_000
    assert (await service.state(1)).open_bets == []
    assert "Undo" not in button_labels(panel)
    assert "done." in layout_text(panel)


@pytest.mark.parametrize("ticked", [True, False])
async def test_the_dm_box_decides_whether_the_player_is_told(service, economy, ticked):
    await economy.set_wallet(1, 1_000)
    target = DmUser(1)
    panel = await open_fix(service, target=target)
    modal = await open_form(panel, "Wallet")
    fill(modal, "answer", "+500")
    tick(modal, "notify", ticked)
    fill(modal, "reason", "Refund")
    shown = FakeInteraction(FakeUser(OWNER))
    await modal.on_submit(shown)
    footer = (
        "The player will get a DM about it" if ticked else "The player won't be told"
    )
    assert f"-# {footer}" in layout_text(panel)

    done = FakeInteraction(FakeUser(OWNER))
    await press(panel, "Confirm", done)
    assert len(target.dms) == (1 if ticked else 0)
    assert ("They were sent a DM." in layout_text(panel)) is ticked


async def test_a_double_click_on_confirm_makes_the_fix_once(service, economy):
    await economy.set_wallet(1, 1_000)
    panel = await open_fix(service)
    modal = await open_form(panel, "Wallet")
    fill(modal, "answer", "+500")
    fill(modal, "reason", "Refund")
    await modal.on_submit(FakeInteraction(FakeUser(OWNER)))
    confirm = button(panel, "Confirm")
    await confirm.callback(FakeInteraction(FakeUser(OWNER)))
    await confirm.callback(FakeInteraction(FakeUser(OWNER)))  # the stale button
    assert await economy.wallet(1) == 1_500


async def test_linking_and_unlinking_a_riot_account_can_be_undone(db, economy):
    from butterbot.features.riot.repository import LinkRepository
    from butterbot.features.riot.rules import Found
    from butterbot.features.riot.service import Game, LinkService

    async def find(name, tag, region):
        return Found("Amy", "EU2", "vp", "eu") if name.lower() == "amy" else None

    links = LinkService(LinkRepository(db))
    links.register("valorant", Game(find, None))
    service = PlayerService(PlayerRepository(db, economy), lambda: NOW, links)
    with pytest.raises(BadInput, match="haven't linked"):
        await service.riot_link(1, "-", OWNER, "troll link")
    with pytest.raises(BadInput, match="wasn't found"):
        await service.riot_link(1, "nobody#x", OWNER, "wrong")

    fix = await service.riot_link(1, "amy#eu2", OWNER, "asked in chat")
    assert (fix.before, fix.after) == ("Not linked", "Amy#EU2")
    assert await links.get(1) is None  # only a preview so far
    undo = await fix.run()
    assert (await links.get(1)).riot_id == "Amy#EU2"
    await undo()
    assert await links.get(1) is None

    await links.save(await links.find(1, "amy", "eu2"))
    fix = await service.riot_link(1, "-", OWNER, "troll link")
    assert (fix.before, fix.after) == ("Amy#EU2", "Not linked")
    undo = await fix.run()
    assert await links.get(1) is None
    await undo()
    assert (await links.get(1)).riot_id == "Amy#EU2"
