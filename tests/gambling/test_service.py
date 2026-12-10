"""Bets against a real SQLite database, including the old ways to dodge a loss."""

import asyncio
import random

import pytest

from butterbot.features.economy.errors import InsufficientFunds
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.gambling.blackjack import BlackjackGame
from butterbot.features.gambling.repository import BetAlreadySettled, GamblingRepository
from butterbot.features.gambling.service import BlackjackTable, GamblingService


@pytest.fixture
async def economy(db):
    return EconomyRepository(db)


@pytest.fixture
async def service(db, economy):
    return GamblingService(GamblingRepository(db, economy), economy, random.Random(7))


async def open_bets(db):
    async with db.connection.execute("SELECT COUNT(*) FROM open_bets") as cursor:
        return (await cursor.fetchone())[0]


async def test_bet_bigger_than_the_wallet_is_refused(service, economy, db):
    await economy.set_wallet(1, 50)
    with pytest.raises(InsufficientFunds):
        await service.play_roll(1, 51)
    assert await economy.wallet(1) == 50
    assert await open_bets(db) == 0


async def test_roll_pays_and_records_stats(service, economy, db):
    await economy.set_wallet(1, 1_000)
    rnd = await service.play_roll(1, 100)
    assert await economy.wallet(1) == 1_000 + rnd.net == rnd.balance
    assert rnd.prev_balance == 1_000
    assert rnd.stats["rolls_played"] == 1
    assert len(rnd.history) == 1
    assert await open_bets(db) == 0


async def test_slots_pays_and_records_stats(service, economy):
    await economy.set_wallet(1, 1_000)
    rnd = await service.play_slots(1, 100)
    assert rnd.balance == 1_000 + rnd.net
    assert rnd.stats["slots_played"] == 1


async def test_two_all_in_games_at_once_only_one_is_placed(service, economy):
    # Old exploit: both passed the balance check and a loss could go uncharged.
    await economy.set_wallet(1, 100)
    results = await asyncio.gather(
        service.play_roll(1, 100), service.play_slots(1, 100), return_exceptions=True
    )
    assert sum(isinstance(x, InsufficientFunds) for x in results) == 1
    played = next(x for x in results if not isinstance(x, Exception))
    assert await economy.wallet(1) == 100 + played.net


async def test_spending_during_blackjack_cannot_cancel_the_loss(service, economy, db):
    # Old exploit: spend the wallet mid-game, then the loss couldn't be charged.
    await economy.set_wallet(1, 100)
    game = BlackjackGame(
        100, random.Random(0), deck=list(reversed(["10", "6", "10", "8", "K"]))
    )
    bet_id, wallet = await service.repo.place_bet(1, "blackjack", 100)
    assert wallet == 0  # the stake already left the wallet
    table = BlackjackTable(1, bet_id, game)
    with pytest.raises(InsufficientFunds):
        await economy.transfer(1, 2, 1)  # nothing left to spend
    game.hit()  # bust
    rnd = await service.settle_blackjack(table)
    assert rnd.net == -100 and await economy.wallet(1) == 0
    assert rnd.stats["blackjacks_lost"] == 1


async def test_double_and_split_need_the_money_on_top(service, economy):
    await economy.set_wallet(1, 150)
    table = await service.start_blackjack(1, 100)
    table.game = BlackjackGame(
        100, random.Random(0), deck=list(reversed(["8", "8", "10", "7"]))
    )
    with pytest.raises(InsufficientFunds):
        await service.raise_stake(table)  # needs 100 more, only 50 left
    assert await economy.wallet(1) == 50


async def test_settling_twice_pays_once(service, economy):
    await economy.set_wallet(1, 100)
    table = await service.start_blackjack(1, 100)
    table.game = BlackjackGame(
        100, random.Random(0), deck=list(reversed(["10", "9", "10", "7"]))
    )
    table.game.stand()
    await service.settle_blackjack(table)
    with pytest.raises(BetAlreadySettled):
        await service.settle_blackjack(table)  # a timeout racing the last click
    assert await economy.wallet(1) == 200


async def test_timeout_stands_every_hand(service, economy):
    await economy.set_wallet(1, 300)
    table = await service.start_blackjack(1, 100)
    # Split 8s: hands 8,2 and 8,3 stand at 10 and 11; dealer 10,7 stands on 17.
    table.game = BlackjackGame(
        100, random.Random(0), deck=list(reversed(["8", "8", "10", "7", "2", "3"]))
    )
    await service.raise_stake(table)
    table.game.split()
    table.game.stand_all()
    rnd = await service.settle_blackjack(table)
    assert rnd.bet == 200 and rnd.net == -200
    assert await economy.wallet(1) == 100


async def test_open_bets_are_refunded_on_startup(service, economy, db):
    await economy.set_wallet(1, 500)
    await service.start_blackjack(1, 200)  # bot "crashes" mid-game
    assert await economy.wallet(1) == 300
    assert await service.refund_open_bets() == 1
    assert await economy.wallet(1) == 500
    assert await open_bets(db) == 0
