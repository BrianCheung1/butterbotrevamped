"""The amount box: the default bet, typed amounts and the suggestions."""

import random

import pytest

from butterbot.features.economy.errors import (
    LastBetTooBig,
    NothingAvailable,
    UnreadableAmount,
)
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.gambling.repository import GamblingRepository
from butterbot.features.gambling.service import DEFAULT_BET, GamblingService


@pytest.fixture
async def economy(db):
    return EconomyRepository(db)


@pytest.fixture
async def service(db, economy):
    return GamblingService(GamblingRepository(db, economy), economy, random.Random(7))


async def test_first_game_with_no_amount_bets_the_default(service, economy):
    await economy.set_wallet(1, 50_000)
    assert await service.resolve_bet(1, None, "roll") == DEFAULT_BET
    assert await service.resolve_bet(1, "  ", "roll") == DEFAULT_BET


async def test_default_is_the_whole_wallet_when_smaller(service, economy):
    await economy.set_wallet(1, 300)
    assert await service.resolve_bet(1, None, "slots") == 300


async def test_empty_wallet_is_refused(service, economy):
    await economy.set_wallet(1, 0)
    with pytest.raises(NothingAvailable):
        await service.resolve_bet(1, None, "roll")


async def test_no_amount_repeats_the_last_bet_on_that_game(service, economy):
    await economy.set_wallet(1, 100_000)
    await service.play_roll(1, 7_500)
    assert await service.resolve_bet(1, None, "roll") == 7_500
    # Each game remembers its own.
    assert await service.resolve_bet(1, None, "slots") == DEFAULT_BET


async def test_last_bet_bigger_than_the_wallet_is_refused_not_shrunk(service, economy):
    await economy.set_wallet(1, 10_000)
    await service.play_roll(1, 10_000)
    await economy.set_wallet(1, 4_000)
    with pytest.raises(LastBetTooBig) as e:
        await service.resolve_bet(1, None, "roll")
    assert "$10,000" in e.value.message and "$4,000" in e.value.message


async def test_typed_amounts(service, economy):
    await economy.set_wallet(1, 20_000)
    assert await service.resolve_bet(1, "5k", "roll") == 5_000
    assert await service.resolve_bet(1, "25%", "roll") == 5_000
    assert await service.resolve_bet(1, "all", "roll") == 20_000
    with pytest.raises(UnreadableAmount):
        await service.resolve_bet(1, "lots", "roll")


async def test_suggestions_show_what_each_comes_to(service, economy):
    await economy.set_wallet(1, 100_000)
    assert await service.suggestions(1, "roll", "") == [
        ("Default — $1,000", "1000"),
        ("25% — $25,000", "25%"),
        ("50% — $50,000", "50%"),
        ("💰 All in — $100,000", "all"),
    ]
    await service.play_roll(1, 5_000)
    wallet = await economy.wallet(1)
    options = await service.suggestions(1, "roll", "2k")
    assert options[0] == ("Bet $2,000", "2k")
    assert options[1] == ("🔁 Last bet — $5,000", "5000")
    assert options[-1] == (f"💰 All in — ${wallet:,}", "all")


async def test_suggestion_for_an_unreadable_amount_explains(service, economy):
    await economy.set_wallet(1, 100)
    label, value = (await service.suggestions(1, "roll", "lots"))[0]
    assert label.startswith("Couldn't read lots") and value == "lots"
    assert len(label) <= 100


async def test_suggestions_skip_a_last_bet_the_wallet_cant_cover(service, economy):
    await economy.set_wallet(1, 10_000)
    await service.play_roll(1, 10_000)
    await economy.set_wallet(1, 100)
    labels = [n for n, _ in await service.suggestions(1, "roll", "")]
    assert not any("Last bet" in n for n in labels)
