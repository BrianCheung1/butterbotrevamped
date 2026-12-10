"""The daily lottery: tickets, the limit, the pot, and draws held once."""

import random
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from butterbot.features.economy.errors import InsufficientFunds
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.lottery import rules
from butterbot.features.lottery.cog import LotteryPanel, draw_embed, how_it_works
from butterbot.features.lottery.repository import LotteryRepository, TicketLimit
from butterbot.features.lottery.service import LotteryService

DAY = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)


@pytest.fixture
async def setup(db):
    economy = EconomyRepository(db)
    now = [DAY]
    service = LotteryService(
        LotteryRepository(db, economy), random.Random(1), lambda: now[0]
    )
    for user_id in (1, 2, 3):
        await economy.set_wallet(user_id, 200_000)
    return service, economy, now


def test_the_pot_keeps_90_percent():
    assert rules.pot(10) == 9_000
    assert rules.pot(0) == 0
    assert "90%" in how_it_works() and "$1,000" in how_it_works()


def test_winner_is_weighted_by_tickets():
    rng = random.Random(0)
    wins = [rules.pick_winner([(1, 99), (2, 1)], rng) for _ in range(1000)]
    assert wins.count(1) > 950


async def test_buying_tickets_takes_the_money_and_stops_at_the_limit(setup):
    service, economy, _ = setup
    assert await service.buy(1, 30) == (30, 170_000)
    # Asking past the limit buys what fits.
    assert await service.buy(1, 90) == (rules.MAX_TICKETS, 100_000)
    with pytest.raises(TicketLimit):
        await service.buy(1, 1)
    assert await economy.wallet(1) == 100_000


async def test_tickets_need_the_money(setup):
    service, economy, _ = setup
    await economy.set_wallet(1, 500)
    with pytest.raises(InsufficientFunds):
        await service.buy(1, 1)
    assert (await service.status(1)).mine == 0


async def test_status_shows_pot_odds_and_draw_time(setup):
    service, _, _ = setup
    await service.buy(1, 30)
    await service.buy(2, 10)
    status = await service.status(1)
    assert (status.tickets, status.players, status.mine) == (40, 2, 30)
    assert status.pot == 36_000
    assert status.chance == 0.75
    assert status.draws_at == datetime(2026, 12, 11, tzinfo=UTC)


async def test_a_draw_pays_the_winner_once_and_starts_a_new_day(setup):
    service, economy, now = setup
    await service.buy(1, 30)
    await service.buy(2, 10)
    assert await service.draw_due() == []  # the day isn't over yet

    now[0] = DAY + timedelta(days=1, minutes=1)
    [draw] = await service.draw_due()
    assert (draw.pot, draw.tickets, draw.players) == (36_000, 40, 2)
    wallets = {u: await economy.wallet(u) for u in (1, 2)}
    winner, loser = (1, 2) if draw.winner_id == 1 else (2, 1)
    paid = {1: 170_000, 2: 190_000}
    assert wallets[winner] == paid[winner] + 36_000
    assert wallets[loser] == paid[loser]

    assert await service.draw_due() == []  # never drawn twice
    status = await service.status(1)
    assert (status.tickets, status.mine) == (0, 0)  # a fresh draw
    assert status.last.winner_id == draw.winner_id


async def test_draws_missed_while_offline_are_held_later(setup):
    service, _, now = setup
    await service.buy(1, 5)
    now[0] = DAY + timedelta(days=1)
    await service.buy(2, 5)
    now[0] = DAY + timedelta(days=3)  # offline for two midnights
    draws = await service.draw_due()
    assert [d.draw_date for d in draws] == ["2026-12-10", "2026-12-11"]
    assert [d.winner_id for d in draws] == [1, 2]


async def test_draw_card_names_the_winner():
    draw = SimpleNamespace(winner_id=7, pot=36_000, tickets=40, players=2)
    embed = draw_embed(draw)
    assert "<@7> won **$36,000**" in embed.description


class FakeInteraction:
    def __init__(self):
        self.user = SimpleNamespace(id=1)
        self.edits = []
        self.response = SimpleNamespace(edit_message=self._edit)

    async def _edit(self, **kwargs):
        self.edits.append(kwargs)


async def test_panel_buys_and_updates(setup):
    service, _, _ = setup
    user = SimpleNamespace(
        id=1, display_name="Tester", display_avatar=SimpleNamespace(url="https://x")
    )
    panel = LotteryPanel(service, user, await service.status(1))
    await panel.buy_ten.callback(i := FakeInteraction())
    embed = i.edits[-1]["embed"]
    assert embed.description.startswith("✅ You have **10** ticket(s)")
    fields = {f.name: f.value for f in embed.fields}
    assert fields["💰 Pot"] == "**$9,000**"
    assert fields["🎯 Yours"].startswith("**10** ticket(s) • 100.0%")

    await panel.buy(i := FakeInteraction(), 0)
    assert i.edits[-1]["embed"].description.startswith("❌ Type a number")
