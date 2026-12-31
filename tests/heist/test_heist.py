"""Heists against a real SQLite database."""

import asyncio
import random

import pytest

from butterbot.features.economy.errors import InsufficientFunds
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.gambling.repository import GamblingRepository
from butterbot.features.heist import rules
from butterbot.features.heist.errors import (
    AlreadyInHeist,
    AlreadyJoined,
    AlreadyStartedOne,
    BadBet,
    HeistStarted,
)
from butterbot.features.heist.repository import HeistRepository
from butterbot.features.heist.service import HeistService


class FixedRng(random.Random):
    def __init__(self, roll: float) -> None:
        super().__init__(1)
        self.roll = roll

    def random(self) -> float:
        return self.roll


@pytest.fixture
async def economy(db):
    return EconomyRepository(db)


@pytest.fixture
async def bets(db, economy):
    return GamblingRepository(db, economy)


def make_service(db, economy, bets, roll):
    return HeistService(HeistRepository(db, economy, bets), FixedRng(roll))


async def heist_stats(db, user_id):
    async with db.connection.execute(
        "SELECT * FROM user_heist_stats WHERE user_id = ?", (user_id,)
    ) as cursor:
        return dict(await cursor.fetchone())


def test_win_chance():
    assert rules.win_chance(0) == pytest.approx(0.40)  # a crew of tiny bets
    assert rules.win_chance(1) == pytest.approx(0.40)
    assert rules.win_chance(3) == pytest.approx(0.44)
    assert rules.win_chance(5) == pytest.approx(0.48)
    assert rules.win_chance(10) == pytest.approx(0.48)


def test_heist_never_pays_on_average():
    for crew in range(1, 21):
        assert 2 * rules.win_chance(crew) - 1 < 0


def test_small_bets_dont_count_toward_the_crew():
    assert rules.crew_size([1, 1, 1, 1, 50_000]) == 1
    assert rules.crew_size([1_000, 2_000]) == 2


def test_bets_are_read_like_every_other_amount():
    from butterbot.features.economy.rules import parse_number

    assert parse_number(" 5,000 ") == 5000
    assert parse_number("1_000") == 1000
    assert parse_number("²") is None
    assert parse_number("12abc") is None


async def test_bet_is_taken_when_joining(db, economy, bets):
    service = make_service(db, economy, bets, 0.0)
    await economy.set_wallet(1, 1_000)
    heist = service.start(1)
    assert await service.join(heist, 1, " 400 ") == 400
    assert await economy.wallet(1) == 600


async def test_double_submit_charges_once(db, economy, bets):
    service = make_service(db, economy, bets, 0.0)
    await economy.set_wallet(1, 1_000)
    heist = service.start(9)
    results = await asyncio.gather(
        service.join(heist, 1, "300"),
        service.join(heist, 1, "500"),
        return_exceptions=True,
    )
    assert sum(isinstance(r, AlreadyJoined) for r in results) == 1
    assert len(heist.bets) == 1
    assert await economy.wallet(1) in (700, 500)


async def test_cant_be_in_two_heists(db, economy, bets):
    service = make_service(db, economy, bets, 0.0)
    await economy.set_wallet(1, 1_000)
    first, second = service.start(8), service.start(9)
    await service.join(first, 1, "100")
    with pytest.raises(AlreadyInHeist):
        await service.join(second, 1, "100")
    with pytest.raises(AlreadyInHeist):
        service.start(1)


async def test_one_heist_per_creator(db, economy, bets):
    service = make_service(db, economy, bets, 0.0)
    heist = service.start(1)
    with pytest.raises(AlreadyStartedOne):
        service.start(1)
    await service.finish(heist)
    service.start(1)  # free again once it's over


async def test_bad_bets_are_refused(db, economy, bets):
    service = make_service(db, economy, bets, 0.0)
    await economy.set_wallet(1, 100)
    heist = service.start(9)
    for text in ("abc", "-5", "1.5"):
        with pytest.raises(BadBet):
            await service.join(heist, 1, text)
    with pytest.raises(BadBet):
        await service.join(heist, 1, "0")
    with pytest.raises(InsufficientFunds):
        await service.join(heist, 1, "101")
    assert await economy.wallet(1) == 100
    assert 1 not in service.players


async def test_winner_gets_double_and_stats(db, economy, bets):
    service = make_service(db, economy, bets, 0.0)
    await economy.set_wallet(1, 1_000)
    heist = service.start(1)
    await service.join(heist, 1, "400")
    [result] = await service.finish(heist)
    assert result.won
    assert await economy.wallet(1) == 1_400
    s = await heist_stats(db, 1)
    assert (s["heists_joined"], s["heists_won"], s["total_loot_gained"]) == (1, 1, 400)
    assert service.players == set() and service.creators == set()


async def test_loser_loses_the_bet(db, economy, bets):
    service = make_service(db, economy, bets, 0.99)
    await economy.set_wallet(1, 1_000)
    heist = service.start(1)
    await service.join(heist, 1, "400")
    [result] = await service.finish(heist)
    assert not result.won
    assert await economy.wallet(1) == 600
    s = await heist_stats(db, 1)
    assert (s["heists_lost"], s["total_loot_lost"]) == (1, 400)


async def test_no_joining_after_it_starts(db, economy, bets):
    service = make_service(db, economy, bets, 0.0)
    await economy.set_wallet(1, 1_000)
    heist = service.start(9)
    await service.finish(heist)
    with pytest.raises(HeistStarted):
        await service.join(heist, 1, "100")


async def test_bets_open_at_a_restart_are_refunded(db, economy, bets):
    service = make_service(db, economy, bets, 0.0)
    await economy.set_wallet(1, 1_000)
    heist = service.start(9)
    await service.join(heist, 1, "400")
    # The bot stops here; on the next start:
    assert await bets.refund_open_bets() == 1
    assert await economy.wallet(1) == 1_000


async def test_called_off_heist_refunds_everyone(db, economy, bets):
    service = make_service(db, economy, bets, 0.0)
    await economy.set_wallet(1, 1_000)
    heist = service.start(9)
    await service.join(heist, 1, "400")
    await service.call_off(heist)
    assert await economy.wallet(1) == 1_000
    assert service.players == set() and service.creators == set()
