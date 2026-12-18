"""/blackjack's buttons on a stacked deck: each move pays exactly its result,
and every game ends with the books balanced and the player free to play again.
Cards are listed in draw order: player, player, dealer, dealer, then any hits."""

import discord
import pytest

from butterbot.features.economy.errors import EconomyError
from butterbot.features.gambling import service as service_module
from butterbot.features.gambling.blackjack import BlackjackGame
from butterbot.features.gambling.cog import Gambling
from butterbot.features.gambling.views import BlackjackResult, BlackjackView
from tests.fakes import (
    FakeBot,
    FakeInteraction,
    FakeMessage,
    assert_books_balance,
    http_error,
    items,
    layout_text,
    press,
)

START = 10_000
BET = 1000


@pytest.fixture
async def bot(db):
    bot = FakeBot(db)
    await bot.economy.repo.set_wallet(1, START)
    return bot


@pytest.fixture
def cog(bot):
    return Gambling(bot)


@pytest.fixture
def deal(monkeypatch):
    """deal(*cards): every game started after this draws these cards."""

    def stack(*cards: str) -> None:
        monkeypatch.setattr(
            service_module,
            "BlackjackGame",
            lambda bet, rng: BlackjackGame(bet, rng, deck=list(reversed(cards))),
        )

    return stack


async def start(cog) -> tuple[FakeInteraction, object]:
    await cog.blackjack.callback(cog, i := FakeInteraction(), str(BET))
    return i, i.original_edits[-1]["view"]


async def finished(bot, change: int) -> None:
    """The game is over: paid exactly `change`, books balanced, player free."""
    assert await bot.wallet(1) == START + change
    assert 1 not in bot.active_blackjack_players
    await assert_books_balance(bot, 1)


# ---------------- Moves ----------------


async def test_hit_draws_a_card_and_busting_loses_the_bet(cog, bot, deal):
    deal("5", "6", "10", "7", "2", "K")
    _, view = await start(cog)
    await press(view, "Hit", i := FakeInteraction())  # 13: still playing
    [shown] = i.edits
    assert shown["view"] is view and not view.table.game.done
    await press(view, "Hit", i := FakeInteraction())  # 23: bust
    assert isinstance(i.edits[0]["view"], BlackjackResult)
    await finished(bot, -BET)


async def test_double_down_doubles_the_stake_and_the_win(cog, bot, deal):
    deal("5", "6", "10", "7", "10")  # 21 against 17
    _, view = await start(cog)
    await press(view, "Double down", FakeInteraction())
    assert view.table.game.bets == [2 * BET]
    await finished(bot, 2 * BET)


async def test_split_plays_two_hands_and_pays_both(cog, bot, deal):
    deal("8", "8", "10", "7", "3", "10", "K")  # hands 8,3 and 8,10 against 17
    _, view = await start(cog)
    await press(view, "Split", i := FakeInteraction())
    assert i.edits[0]["view"] is view and len(view.table.game.hands) == 2
    assert await bot.wallet(1) == START - 2 * BET  # the second hand's stake is taken
    await press(view, "Hit", FakeInteraction())  # 8,3,K = 21: on to hand 2
    await press(view, "Stand", FakeInteraction())
    await finished(bot, 2 * BET)


async def test_split_without_the_money_is_refused_privately(cog, bot, deal):
    deal("8", "8", "10", "7")
    await bot.economy.repo.set_wallet(1, BET)
    _, view = await start(cog)  # the whole wallet is on the table
    await press(view, "Split", i := FakeInteraction())
    [refusal] = i.sent
    assert refusal["ephemeral"] and "Not enough money" in refusal["embed"].description
    assert len(view.table.game.hands) == 1 and not view.table.game.done


async def test_fold_gives_back_half_the_bet(cog, bot, deal):
    deal("10", "6", "10", "7")
    _, view = await start(cog)
    await press(view, "Fold", i := FakeInteraction())
    assert isinstance(i.edits[0]["view"], BlackjackResult)
    await finished(bot, -BET // 2)


async def test_a_move_no_longer_allowed_is_refused(cog, bot, deal):
    # A Fold pressed on a stale message, after a Hit already went through.
    deal("5", "6", "10", "7", "2")
    _, view = await start(cog)
    await press(view, "Hit", FakeInteraction())
    assert next(c for c in items(view) if getattr(c, "label", "") == "Fold").disabled
    await view._move(i := FakeInteraction(), "fold")
    [refusal] = i.sent
    assert refusal["ephemeral"] and "can't do that" in refusal["embed"].description
    assert not view.table.game.done


async def test_a_press_after_the_game_ended_changes_nothing(cog, bot, deal):
    deal("10", "9", "10", "7")
    _, view = await start(cog)
    await press(view, "Stand", FakeInteraction())
    await press(view, "Stand", late := FakeInteraction())  # a double click
    assert late.deferred and not late.edits and not late.sent
    await finished(bot, BET)


async def test_a_bet_already_refunded_just_greys_the_buttons(cog, bot, deal):
    # A restart refunds open bets; the old game's last click must not pay again.
    deal("10", "9", "10", "7")
    _, view = await start(cog)
    assert await bot.gambling.refund_open_bets() == 1
    await press(view, "Stand", i := FakeInteraction())
    [shown] = i.edits
    assert shown["view"] is view
    assert all(c.disabled for c in items(view) if isinstance(c, discord.ui.Button))
    await finished(bot, 0)


# ---------------- The deal ----------------


async def test_an_opening_blackjack_pays_at_once(cog, bot, deal):
    deal("A", "K", "10", "7")
    i, view = await start(cog)
    assert isinstance(view, BlackjackResult) and view.message is not None
    assert "Blackjack" in layout_text(view) and i.original_edits[0]["embed"] is None
    await finished(bot, BET * 3 // 2)


async def test_play_again_pressed_twice_starts_one_game(cog, bot, deal):
    deal("10", "9", "10", "7")
    _, view = await start(cog)
    await press(view, "Stand", i := FakeInteraction())
    again = i.edits[0]["view"]
    await press(again, "Play again", first := FakeInteraction())
    assert isinstance(first.original_edits[-1]["view"], BlackjackView)
    await press(again, "Play again", second := FakeInteraction())
    [refusal] = second.sent
    assert refusal["ephemeral"] and "That game is over" in refusal["embed"].description
    assert second.original_edits == []  # the live table keeps its buttons
    # Won BET, then one new bet of BET is out (not two).
    assert await bot.wallet(1) == START
    await press(first.original_edits[-1]["view"], "Stand", FakeInteraction())
    await finished(bot, 2 * BET)


async def test_a_failed_deal_frees_the_player(cog, bot, monkeypatch):
    async def broken(user_id, bet):
        raise EconomyError("The table is closed.")

    monkeypatch.setattr(bot.gambling, "start_blackjack", broken)
    with pytest.raises(EconomyError):  # the cog's error handler refuses it
        await cog.blackjack.callback(cog, FakeInteraction(), str(BET))
    await finished(bot, 0)  # not stuck "already in a game"


# ---------------- Timeout ----------------


async def test_a_timeout_shows_the_result_on_the_games_message(cog, bot, deal):
    deal("5", "6", "10", "7", "2", "10")
    _, view = await start(cog)
    await press(view, "Hit", FakeInteraction())  # 13 against 17
    view.message = message = FakeMessage(5)  # kept from the command's reply
    await view.on_timeout()
    [shown] = message.edits
    assert isinstance(shown["view"], BlackjackResult)
    assert "Out of time" in layout_text(shown["view"])
    await finished(bot, -BET)


async def test_a_timeout_without_a_click_edits_the_message(cog, bot, deal):
    deal("10", "9", "10", "7")
    _, view = await start(cog)
    view.origin, view.message = None, (message := FakeMessage(5))
    await view.on_timeout()
    [shown] = message.edits
    assert isinstance(shown["view"], BlackjackResult)
    await finished(bot, BET)


async def test_a_timeout_survives_a_deleted_message(cog, bot, deal):
    deal("10", "9", "10", "7")
    _, view = await start(cog)

    async def gone(**kwargs):
        raise http_error("Unknown Message", 404, discord.NotFound)

    view.origin, view.message = None, FakeMessage(5)
    view.message.edit = gone
    await view.on_timeout()  # logged, not raised
    await finished(bot, BET)


async def test_a_timeout_after_the_game_ended_does_nothing(cog, bot, deal):
    deal("10", "9", "10", "7")
    _, view = await start(cog)
    await press(view, "Stand", FakeInteraction())
    view.message = message = FakeMessage(5)
    await view.on_timeout()
    assert message.edits == []
    await finished(bot, BET)
