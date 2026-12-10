"""The daily lottery: tickets and the limit, the free /daily ticket, the prize,
the jackpot, and draws held once."""

import random
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from butterbot.features.economy.errors import InsufficientFunds
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.lottery import rules
from butterbot.features.lottery.cog import LotteryPanel
from butterbot.features.lottery.repository import Entry, LotteryRepository, TicketLimit
from butterbot.features.lottery.service import LotteryService
from butterbot.features.lottery.views import daily_line, draw_embed, how_it_works

DAY = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)


class Rigged(random.Random):
    """Picks the first player and decides whether the jackpot hits."""

    def __init__(self, jackpot: bool):
        super().__init__(0)
        self.jackpot = jackpot

    def choices(self, population, weights=None, k=1):
        return [population[0]]

    def randrange(self, n):
        return 0 if self.jackpot else 1


@pytest.fixture
async def setup(db):
    economy = EconomyRepository(db)
    now = [DAY]
    repo = LotteryRepository(db, economy)
    service = LotteryService(repo, Rigged(jackpot=False), lambda: now[0])
    for user_id in (1, 2, 3):
        await economy.set_wallet(user_id, 200_000)
    return service, economy, now


# ---------------- The numbers ----------------


def test_prize_is_the_bonus_plus_90_percent_of_ticket_money():
    assert rules.prize(0) == 25_000
    assert rules.prize(10) == 25_000 + 9_000


def test_tickets_pay_on_average_until_250_are_sold():
    def average_return(sold):
        return rules.prize(sold) / sold - rules.TICKET_PRICE

    assert average_return(10) > 0
    assert average_return(249) > 0
    assert average_return(251) < 0


def test_jackpot_odds_and_growth():
    rng = random.Random(0)
    hits = sum(rules.jackpot_hit(rng) for _ in range(20_000))
    assert 800 < hits < 1_200  # about 1 in 20
    assert rules.next_jackpot(70_000, hit=False) == 80_000
    assert rules.next_jackpot(70_000, hit=True) == rules.JACKPOT_START


def test_how_it_works_uses_the_real_numbers():
    text = how_it_works()
    for part in ("$1,000", "$25,000", "90%", "1 in 20", "$10,000", "/daily"):
        assert part in text


def test_winner_is_weighted_by_tickets():
    rng = random.Random(0)
    wins = [rules.pick_winner([(1, 99), (2, 1)], rng) for _ in range(1000)]
    assert wins.count(1) > 950


# ---------------- Tickets ----------------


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
    assert (await service.status(1)).mine.tickets == 0


async def test_daily_gives_one_free_ticket_that_adds_nothing_to_the_prize(setup):
    service, economy, _ = setup
    status = await service.daily_ticket(1)
    assert status.mine == Entry(1, 0, 1)
    assert status.prize == rules.BONUS_PRIZE
    assert (await service.daily_ticket(1)).mine.free == 1  # only one a day
    await service.buy(1, 100)  # the free ticket doesn't use up the limit
    status = await service.status(1)
    assert (status.mine.paid, status.mine.tickets) == (100, 101)
    assert await economy.wallet(1) == 100_000
    line = daily_line(status)
    assert "Free lottery ticket added" in line and "$115,000" in line


async def test_status_shows_prize_jackpot_odds_and_draw_time(setup):
    service, _, _ = setup
    await service.buy(1, 30)
    await service.buy(2, 10)
    status = await service.status(1)
    assert (status.tickets, status.players, status.mine.tickets) == (40, 2, 30)
    assert status.prize == 25_000 + 36_000
    assert status.jackpot == rules.JACKPOT_START
    assert status.chance == 0.75
    assert status.draws_at == datetime(2026, 12, 11, tzinfo=UTC)


# ---------------- Draws ----------------


async def test_a_draw_always_has_a_winner_and_the_jackpot_grows(setup):
    service, economy, now = setup
    await service.buy(1, 30)
    await service.daily_ticket(2)  # a free ticket can win too
    assert await service.draw_due() == []  # the day isn't over yet

    now[0] = DAY + timedelta(days=1, minutes=1)
    [result] = await service.draw_due()
    draw = result.draw
    assert (draw.winner_id, draw.prize, draw.jackpot) == (1, 25_000 + 27_000, 0)
    assert (draw.tickets, draw.players) == (31, 2)
    assert await economy.wallet(1) == 170_000 + 52_000
    assert result.jackpot_now == rules.JACKPOT_START + rules.JACKPOT_GROWTH
    assert [e.user_id for e in result.top] == [1, 2]

    assert await service.draw_due() == []  # never drawn twice
    status = await service.status(1)
    assert (status.tickets, status.last.winner_id) == (0, 1)  # a fresh draw
    assert status.jackpot == 60_000


async def test_hitting_the_jackpot_pays_it_and_resets_it(setup, db):
    _, economy, now = setup
    service = LotteryService(
        LotteryRepository(db, economy), Rigged(jackpot=True), lambda: now[0]
    )
    await service.buy(1, 10)
    now[0] = DAY + timedelta(days=1)
    [result] = await service.draw_due()
    assert result.draw.jackpot == rules.JACKPOT_START
    assert result.draw.total == 25_000 + 9_000 + 50_000
    assert await economy.wallet(1) == 190_000 + result.draw.total
    assert result.jackpot_now == rules.JACKPOT_START
    embed = draw_embed(result)
    assert "JACKPOT" in embed.title and "**$84,000**" in embed.description


async def test_draws_missed_while_offline_are_held_later(setup):
    service, _, now = setup
    await service.buy(1, 5)
    now[0] = DAY + timedelta(days=1)
    await service.buy(2, 5)
    now[0] = DAY + timedelta(days=3)  # offline for two midnights
    results = await service.draw_due()
    assert [r.draw.draw_date for r in results] == ["2026-12-10", "2026-12-11"]
    assert [r.draw.winner_id for r in results] == [1, 2]
    assert results[-1].jackpot_now == rules.JACKPOT_START + 2 * rules.JACKPOT_GROWTH


# ---------------- The panel ----------------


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
    await service.daily_ticket(1)
    panel = LotteryPanel(service, user, await service.status(1))
    await panel.buy_ten.callback(i := FakeInteraction())
    embed = i.edits[-1]["embed"]
    assert embed.description.startswith("✅ You've bought **10** ticket(s)")
    fields = {f.name: f.value for f in embed.fields}
    assert fields["🏆 Tonight's prize"] == "**$34,000**"
    assert fields["💎 Jackpot"].startswith("**$50,000**")
    assert fields["🎯 Yours"].startswith("**11** ticket(s) (1 free) • 100.0%")

    await panel.buy(i := FakeInteraction(), 0)
    assert i.edits[-1]["embed"].description.startswith("❌ Type a number")
