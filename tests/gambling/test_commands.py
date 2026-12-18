"""/roll, /slots and /blackjack run end to end: the real commands and buttons,
the real services, a test database. Every game must leave the wallet changed
by exactly the result, and no bet left open."""

import pytest

from butterbot.features.gambling.cog import Gambling
from butterbot.features.gambling.views import (
    BlackjackResult,
    BlackjackView,
    PlayAgainView,
)
from tests.fakes import (
    FakeBot,
    FakeInteraction,
    FakeUser,
    assert_books_balance,
    fill,
    labels,
    press,
    refused,
)

START = 10_000


@pytest.fixture
async def bot(db):
    bot = FakeBot(db)
    await bot.economy.repo.set_wallet(1, START)
    return bot


@pytest.fixture
def cog(bot):
    return Gambling(bot)


# ---------------- Roll and slots ----------------


@pytest.mark.parametrize("game", ["roll", "slots"])
async def test_a_game_pays_exactly_its_result(cog, bot, game):
    i = FakeInteraction()
    await getattr(cog, game).callback(cog, i, "1000")
    assert i.deferred  # public: everyone sees the game
    [shown] = i.original_edits
    assert isinstance(shown["view"], PlayAgainView)
    await assert_books_balance(bot, 1)
    change = await bot.wallet(1) - START
    if game == "roll":
        assert change in (-1000, 0, 1000)
    else:
        assert change == -1000 or change > 0


async def test_play_again_plays_the_same_bet(cog, bot):
    await cog.roll.callback(cog, first := FakeInteraction(), "1000")
    again = first.original_edits[0]["view"]
    await press(again, "Roll again", i := FakeInteraction())
    assert i.original_edits and isinstance(i.original_edits[0]["view"], PlayAgainView)
    await assert_books_balance(bot, 1)


async def test_play_again_without_the_money_is_refused_privately(cog, bot):
    await cog.roll.callback(cog, first := FakeInteraction(), "1000")
    again = first.original_edits[0]["view"]
    await bot.economy.repo.set_wallet(1, 0)
    await press(again, "Roll again", i := FakeInteraction())
    [refusal] = i.followups
    assert refusal["ephemeral"]
    [shown] = i.original_edits  # the last result stays, its buttons greyed
    assert shown == {"view": again} and all(c.disabled for c in again.children)


async def test_someone_else_cant_play_again(cog):
    await cog.roll.callback(cog, first := FakeInteraction(), "1000")
    again = first.original_edits[0]["view"]
    i = FakeInteraction(FakeUser(2))
    assert not await again.interaction_check(i)
    [refusal] = i.sent
    assert refusal["ephemeral"] and not i.original_edits


async def test_a_bet_too_big_is_refused_before_anything_is_posted(cog, bot):
    i = FakeInteraction()
    await refused(cog, i, cog.slots.callback(cog, i, "50000"))
    assert not i.deferred
    assert await bot.wallet(1) == START


async def test_no_other_game_during_blackjack(cog, bot):
    bot.active_blackjack_players.add(1)
    await cog.roll.callback(cog, i := FakeInteraction(), "1000")
    [refusal] = i.sent
    assert refusal["ephemeral"] and not i.deferred
    assert await bot.wallet(1) == START


# ---------------- Blackjack ----------------
# FakeBot's seed 1 deals a hand that doesn't end at the deal and can double.


async def start_blackjack(cog, bet: str = "1000") -> BlackjackView:
    await cog.blackjack.callback(cog, i := FakeInteraction(), bet)
    view = i.original_edits[-1]["view"]
    assert isinstance(view, BlackjackView), "seed 1 should deal a game to play"
    return view


async def test_standing_settles_the_game(cog, bot):
    view = await start_blackjack(cog)
    assert 1 in bot.active_blackjack_players
    await press(view, "Stand", i := FakeInteraction())
    assert view.table.game.done
    [result] = i.edits
    assert isinstance(result["view"], BlackjackResult)
    assert 1 not in bot.active_blackjack_players
    await assert_books_balance(bot, 1)


async def test_a_timeout_stands_and_pays(cog, bot):
    view = await start_blackjack(cog)
    await view.on_timeout()
    assert view.table.game.done
    assert 1 not in bot.active_blackjack_players
    await assert_books_balance(bot, 1)


async def test_doubling_without_the_money_is_refused_privately(cog, bot):
    view = await start_blackjack(cog, "all")  # nothing left to double with
    await press(view, "Double down", i := FakeInteraction())
    [refusal] = i.sent
    assert refusal["ephemeral"] and "Not enough money" in refusal["embed"].description
    assert not view.table.game.done


async def test_only_the_player_can_press_the_buttons(cog):
    view = await start_blackjack(cog)
    assert not await view.interaction_check(i := FakeInteraction(FakeUser(2)))
    assert i.sent[0]["ephemeral"]


async def test_change_bet_plays_again_with_the_typed_amount(cog, bot):
    await cog.roll.callback(cog, first := FakeInteraction(), "1000")
    again = first.original_edits[0]["view"]
    await press(again, "Change bet", opened := FakeInteraction())
    [modal] = opened.modals
    wallet = await bot.wallet(1)
    assert labels(modal) == {
        "New bet": f"In your wallet: ${wallet:,} • Last bet: $1,000"
    }
    fill(modal, "amount", "2500")
    await modal.on_submit(i := FakeInteraction())
    assert i.deferred and isinstance(i.original_edits[0]["view"], PlayAgainView)
    assert abs(await bot.wallet(1) - wallet) in (0, 2500)  # the new bet was played
    await assert_books_balance(bot, 1)


async def test_change_bet_too_big_is_refused_privately(cog, bot):
    await cog.slots.callback(cog, first := FakeInteraction(), "1000")
    again = first.original_edits[0]["view"]
    await press(again, "Change bet", opened := FakeInteraction())
    [modal] = opened.modals
    fill(modal, "amount", "999999999")
    await modal.on_submit(i := FakeInteraction())
    [refusal] = i.followups
    assert refusal["ephemeral"]
    [shown] = i.original_edits  # the last result stays, its buttons greyed
    assert shown == {"view": again} and all(c.disabled for c in again.children)
    await assert_books_balance(bot, 1)


async def test_a_change_bet_form_sent_after_playing_again_is_refused(cog, bot):
    await cog.roll.callback(cog, first := FakeInteraction(), "1000")
    again = first.original_edits[0]["view"]
    await press(again, "Change bet", opened := FakeInteraction())
    [modal] = opened.modals
    await press(again, "Roll again", FakeInteraction())  # the game moved on
    wallet = await bot.wallet(1)
    fill(modal, "amount", "2500")
    await modal.on_submit(i := FakeInteraction())
    [refusal] = i.sent
    assert refusal["ephemeral"] and not i.original_edits
    assert await bot.wallet(1) == wallet  # nothing played
    await assert_books_balance(bot, 1)
