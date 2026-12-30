"""/bet valorant end to end: opening, stakes from the card, settling from the
game (or by a mod), and the money books after each."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from butterbot.features.bets import rules, views
from butterbot.features.bets.cog import Bets
from butterbot.features.bets.rules import LOSE, WIN, Status
from butterbot.features.riot.repository import Link
from tests.fakes import (
    FakeBot,
    FakeChannel,
    FakeInteraction,
    FakeMessage,
    FakeUser,
    assert_books_balance,
    fill,
    items,
    layout_text,
    press,
)

T0 = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)
MIN = timedelta(minutes=1)
MOD, A, B, C = FakeUser(1, "Mod"), FakeUser(2, "A"), FakeUser(3, "B"), FakeUser(4, "C")
# The shape PlayerRepository.all() gives: name and tag as Riot writes them.
PLAYER = {"name": "Jett", "tag": "NA1", "puuid": "p1"}


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
async def bot(db):
    bot = FakeBot(db)
    for user in (A, B, C):
        await bot.economy.repo.set_wallet(user.id, 10_000)

    async def locate(name, tag, region=None):
        return "na", "p1"

    async def game_after(puuid, region, since):
        return bot.found_game

    async def players():
        return [PLAYER]

    bot.found_game = None  # what game_after finds
    bot.valorant = SimpleNamespace(
        api=SimpleNamespace(configured=True),
        repo=SimpleNamespace(all=players),
        locate=locate,
        game_after=game_after,
    )
    bot.channel = FakeChannel(7)
    bot.channel.guild = SimpleNamespace(
        id=5, name="Server", get_member=lambda user_id: None
    )
    bot.get_channel = lambda channel_id: bot.channel
    bot.bets.clock = Clock()
    return bot


@pytest.fixture
async def cog(bot):
    cog = Bets(bot)
    await cog.cog_load()
    yield cog
    await cog.cog_unload()


def interaction(bot, user) -> FakeInteraction:
    i = FakeInteraction(user, bot.channel)
    i.client = bot
    i.message = FakeMessage()
    return i


async def open_bet(cog, bot, minutes=None):
    await cog.valorant_bet.callback(
        cog, i := interaction(bot, MOD), "jett#na1", minutes
    )
    card = i.followups[0]["view"]
    [bet] = await bot.bets.repo.waiting()
    return bet, card


async def stake(cog, bot, card, user, label, amount):
    await press(card, label, click := interaction(bot, user))
    [form] = click.modals
    fill(form, "amount", amount)
    await form.on_submit(submitted := interaction(bot, user))
    return submitted


def game(mine, theirs, start=T0 + MIN):
    return {
        "id": "m1", "map": "Ascent",
        "started_at": start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "rounds": {"red": mine, "blue": theirs},
        "players": [{"puuid": "p1", "team": "Red"}],
    }  # fmt: skip


async def test_a_mod_opens_a_card_anyone_can_bet_on(cog, bot):
    bet, card = await open_bet(cog, bot)
    assert bet.player == "Jett#NA1" and bet.closes_at == T0 + rules.WINDOW * MIN
    assert bet.message_id is not None
    text = layout_text(card)
    assert "Will **Jett#NA1** win their next game?" in text
    labels = [getattr(c.item, "label", None) for c in items(card) if hasattr(c, "item")]
    assert labels == ["Bet Win", "Bet Lose", "Mod tools"]

    placed = await stake(cog, bot, card, A, "Bet Win", "1k")
    assert "$1,000" in layout_text(placed.edits[0]["view"])  # the card, redrawn
    assert placed.followups[0]["ephemeral"]
    assert await bot.wallet(A.id) == 9_000
    await assert_books_balance(bot, A.id)


async def test_only_saved_players_can_be_bet_on(cog, bot):
    await cog.valorant_bet.callback(cog, i := interaction(bot, MOD), "nobody#1", None)
    assert i.sent[0]["ephemeral"] and await bot.bets.repo.waiting() == []


async def test_you_can_add_to_your_side_but_not_switch(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Bet Win", "100")
    await stake(cog, bot, card, A, "Bet Win", "100")
    switched = await stake(cog, bot, card, A, "Bet Lose", "100")
    [refusal] = switched.sent
    assert (
        refusal["ephemeral"]
        and "already bet on **Win**" in refusal["embed"].description
    )
    assert await bot.wallet(A.id) == 9_800


async def test_the_player_can_only_bet_on_themselves_to_win(cog, bot):
    await bot.riot_links.save(
        Link(B.id, "Jett", "NA1", valorant_puuid="p1", valorant_region="na")
    )
    _, card = await open_bet(cog, bot)
    refused = await stake(cog, bot, card, B, "Bet Lose", "100")
    assert refused.sent[0]["ephemeral"] and await bot.wallet(B.id) == 10_000
    await stake(cog, bot, card, B, "Bet Win", "100")
    assert await bot.wallet(B.id) == 9_900


async def test_the_game_settles_it_and_late_stakes_go_back(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Bet Win", "1000")
    await stake(cog, bot, card, B, "Bet Lose", "3000")
    bot.bets.clock.now = T0 + 2 * MIN  # after the game started, still open
    await stake(cog, bot, card, C, "Bet Lose", "500")

    bot.bets.clock.now = T0 + 6 * MIN
    await cog.settle_bets.coro(cog)  # betting closed, no game yet
    assert await bot.bets.repo.waiting()
    bot.found_game = game(13, 7)
    await cog.settle_bets.coro(cog)
    assert await bot.bets.repo.waiting() == []
    assert await bot.wallet(A.id) == 9_000 + 4_000
    assert await bot.wallet(B.id) == 7_000
    assert await bot.wallet(C.id) == 10_000  # placed after the start: given back
    await assert_books_balance(bot, A.id, B.id, C.id)
    bet = await bot.bets.repo.get(1)
    shown = layout_text(bot.channel.messages[bet.message_id].edits[-1]["view"])
    assert "✅ **Win** • 13-7 on Ascent" in shown and "<@2> $4,000" in shown
    assert "given back" in shown


async def test_a_remade_game_gives_every_stake_back(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Bet Win", "1000")
    await stake(cog, bot, card, B, "Bet Lose", "1000")
    bot.bets.clock.now = T0 + 6 * MIN
    bot.found_game = game(1, 0)
    await cog.settle_bets.coro(cog)
    bet = await bot.bets.repo.get(1)
    assert bet.status == Status.REFUNDED and bet.note == "The game was remade"
    assert await bot.wallet(A.id) == await bot.wallet(B.id) == 10_000
    await assert_books_balance(bot, A.id, B.id)


async def test_no_game_in_time_gives_every_stake_back(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Bet Win", "1000")
    bot.bets.clock.now = T0 + 6 * MIN + rules.WAIT_LIMIT
    await cog.settle_bets.coro(cog)
    assert (await bot.bets.repo.get(1)).status == Status.REFUNDED
    assert await bot.wallet(A.id) == 10_000
    await assert_books_balance(bot, A.id)


async def test_betting_closes_on_time(cog, bot):
    _, card = await open_bet(cog, bot, minutes=2)
    bot.bets.clock.now = T0 + 3 * MIN
    await press(card, "Bet Win", click := interaction(bot, A))
    assert click.sent[0]["ephemeral"] and click.modals == []


async def test_mod_tools_cancel_or_settle_by_hand(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Bet Win", "1000")
    await stake(cog, bot, card, B, "Bet Lose", "1000")

    await press(card, "Mod tools", someone := interaction(bot, C))
    assert (
        someone.sent[0]["ephemeral"]
        and "Only mods" in someone.sent[0]["embed"].description
    )

    await press(card, "Mod tools", click := interaction(bot, MOD))
    tools = click.sent[0]["view"]
    assert isinstance(tools, views.ModTools)
    labels = {c.label: c.disabled for c in items(tools) if hasattr(c, "label")}
    assert labels["They won"] and not labels["Give every stake back"]  # still open

    bot.bets.clock.now = T0 + 6 * MIN + rules.HAND_SETTLE_AFTER
    await press(card, "Mod tools", click := interaction(bot, MOD))
    tools = click.sent[0]["view"]
    await press(tools, "They lost", interaction(bot, MOD))
    assert "Settled: **Lose**" in layout_text(tools)
    assert await bot.wallet(B.id) == 11_000 and await bot.wallet(A.id) == 9_000
    assert (await bot.bets.repo.get(1)).note == "Settled by Mod"
    await assert_books_balance(bot, A.id, B.id)


async def test_a_bet_is_paid_once(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Bet Win", "1000")
    await stake(cog, bot, card, B, "Bet Lose", "1000")
    bot.bets.clock.now = T0 + 6 * MIN
    assert await bot.bets.settle_by_hand(1, WIN, "Mod") is None  # game may be on
    bot.bets.clock.now += rules.HAND_SETTLE_AFTER
    assert await bot.bets.settle_by_hand(1, WIN, "Mod")
    assert await bot.bets.settle_by_hand(1, LOSE, "Mod") is None
    assert await bot.bets.cancel(1, "Mod") is None
    assert await bot.wallet(A.id) == 11_000
    await assert_books_balance(bot, A.id, B.id)


async def test_a_server_can_have_only_a_few_bets_waiting(cog, bot):
    for _ in range(rules.OPEN_LIMIT):
        await open_bet_raw(bot)
    with pytest.raises(Exception, match="already has"):
        await open_bet_raw(bot)


async def open_bet_raw(bot):
    return await bot.bets.open(5, 7, MOD.id, "p1", "Jett#NA1", "na")


async def test_a_mod_with_money_on_it_cant_touch_it(cog, bot):
    _, card = await open_bet(cog, bot)
    owner_mod = FakeUser(1, "Mod")
    await bot.economy.repo.set_wallet(owner_mod.id, 5_000)
    await stake(cog, bot, card, owner_mod, "Bet Win", "100")
    await press(card, "Mod tools", click := interaction(bot, owner_mod))
    assert click.sent[0]["ephemeral"] and "money on this bet" in (
        click.sent[0]["embed"].description
    )


async def test_a_one_sided_bet_says_why_it_was_given_back(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Bet Win", "1000")
    bot.bets.clock.now = T0 + 6 * MIN
    bot.found_game = game(13, 7)
    await cog.settle_bets.coro(cog)
    bet = await bot.bets.repo.get(1)
    assert bet.status == Status.REFUNDED and bet.winner == WIN
    assert bet.note == "No one was on the other side • 13-7 on Ascent"
    assert await bot.wallet(A.id) == 10_000


async def test_a_busy_account_lookup_uses_the_saved_account(cog, bot):
    from butterbot.features.valorant.api import ApiUnavailable

    async def down(name, tag, region=None):
        raise ApiUnavailable("status 503")

    bot.valorant.locate = down
    bet, _ = await open_bet(cog, bot)
    assert bet.puuid == "p1"


async def test_bets_are_given_back_when_valorant_goes_away(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Bet Win", "1000")
    bot.valorant = None
    bot.bets.clock.now = T0 + 6 * MIN + rules.WAIT_LIMIT
    await cog.settle_bets.coro(cog)
    assert await bot.wallet(A.id) == 10_000
    await assert_books_balance(bot, A.id)
