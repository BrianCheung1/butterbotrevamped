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
from butterbot.features.lottery.repository import (
    Entry,
    FreeTicketLimit,
    LotteryRepository,
    NoFreeTickets,
    TicketLimit,
)
from butterbot.features.lottery.service import LotteryService
from butterbot.features.lottery.views import (
    daily_line,
    draw_embed,
    how_it_works,
    last_draw_text,
)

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


def test_prize_is_90_percent_of_ticket_money_plus_5k_per_buyer_once_two_buy():
    assert rules.prize(0, 0) == 0
    assert rules.prize(10, 1) == 9_000  # alone: no bonus
    assert rules.prize(10, 2) == 9_000 + 10_000
    assert rules.prize(50, 5) == 45_000 + 25_000
    assert rules.prize(70, 7) == 63_000 + 25_000  # the bonus stops at $25k


def average(mine: int, others: list[int], free: int = 0) -> float:
    """A buyer's average result: chance to win times the prize, minus the cost."""
    paid = mine + sum(others)
    won = rules.prize(paid, 1 + len(others)) * mine / (paid + free)
    return won - mine * rules.TICKET_PRICE


def test_buying_alone_always_loses_a_little():
    for tickets in (1, 10, 100):
        assert average(tickets, []) == -tickets * 100  # 10% of the price


def test_several_players_buying_a_few_each_come_out_ahead():
    assert average(10, [10, 10, 10, 10]) > 0
    assert average(10, [10, 10, 10, 10], free=5) > 0


def test_once_the_lottery_is_busy_it_takes_more_than_it_adds():
    assert average(100, [100] * 9) < 0


def test_jackpot_odds_and_growth():
    rng = random.Random(0)
    hits = sum(rules.jackpot_hit(rng) for _ in range(20_000))
    assert 800 < hits < 1_200  # about 1 in 20
    assert rules.next_jackpot(70_000, hit=False) == 80_000
    assert rules.next_jackpot(70_000, hit=True) == rules.JACKPOT_START


def test_how_it_works_uses_the_real_numbers():
    text = how_it_works()
    for part in (
        "$1,000",
        "$5,000",
        "$25,000",
        "90%",
        "1 in 20",
        "$10,000",
        "/daily",
        "10 free",
    ):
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


async def test_daily_saves_a_free_ticket_and_they_stack(setup):
    service, _, now = setup
    status = await service.daily_ticket(1)
    assert (status.saved, status.mine) == (1, Entry(1, 0, 0))  # not entered yet
    assert (await service.daily_ticket(1)).saved == 1  # only one a day
    for day in range(1, 12):
        now[0] = DAY + timedelta(days=day)
        await service.daily_ticket(1)
    status = await service.status(1)
    assert status.saved == 12
    line = daily_line(status)
    assert "Free ticket saved" in line and "you have **12**" in line


async def test_using_free_tickets_enters_them_without_adding_to_the_prize(setup):
    service, economy, now = setup
    with pytest.raises(NoFreeTickets):
        await service.use_free(1, 1)
    for day in range(12):
        now[0] = DAY + timedelta(days=day)
        await service.daily_ticket(1)
    assert await service.use_free(1, 1) == 1
    # Asking for more than the nightly limit uses what fits; the rest stay saved.
    assert await service.use_free(1, 50) == rules.MAX_FREE_PER_DRAW - 1
    with pytest.raises(FreeTicketLimit):
        await service.use_free(1, 1)
    status = await service.status(1)
    assert (status.mine.free, status.saved, status.prize) == (10, 2, 0)
    await service.buy(1, 100)  # free tickets don't use up the buying limit
    status = await service.status(1)
    assert (status.mine.paid, status.mine.tickets) == (100, 110)
    assert await economy.wallet(1) == 100_000


async def test_claiming_daily_before_the_lottery_still_gets_the_ticket(setup):
    service, economy, now = setup
    assert await service.catch_up_daily_ticket(1) is False  # hasn't claimed
    await economy.claim_daily(1, 2_000, 1, None, DAY - timedelta(hours=2))
    assert await service.catch_up_daily_ticket(1) is True
    assert await service.catch_up_daily_ticket(1) is False  # only once
    assert (await service.status(1)).saved == 1
    now[0] = DAY + timedelta(days=1)  # yesterday's claim doesn't count today
    assert await service.catch_up_daily_ticket(1) is False


async def test_status_shows_prize_jackpot_odds_and_draw_time(setup):
    service, _, _ = setup
    await service.buy(1, 30)
    await service.buy(2, 10)
    status = await service.status(1)
    assert (status.tickets, status.players, status.mine.tickets) == (40, 2, 30)
    assert (status.buyers, status.prize) == (2, 36_000 + 10_000)
    assert status.jackpot == rules.JACKPOT_START
    assert status.chance == 0.75
    assert status.draws_at == datetime(2026, 12, 11, tzinfo=UTC)


# ---------------- Draws ----------------


async def test_a_draw_always_has_a_winner_and_the_jackpot_grows(setup):
    service, economy, now = setup
    await service.buy(1, 30)
    await service.daily_ticket(2)
    await service.use_free(2, 1)  # a free ticket can win too
    assert await service.draw_due() == []  # the day isn't over yet

    now[0] = DAY + timedelta(days=1, minutes=1)
    [result] = await service.draw_due()
    draw = result.draw
    assert (draw.winner_id, draw.prize, draw.jackpot) == (
        1,
        27_000,
        0,
    )  # bought alone: no bonus
    assert (draw.tickets, draw.players) == (31, 2)
    assert await economy.wallet(1) == 170_000 + 27_000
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
    assert result.draw.total == 9_000 + 50_000
    assert await economy.wallet(1) == 190_000 + result.draw.total
    assert result.jackpot_now == rules.JACKPOT_START
    embed = draw_embed(result)
    assert "JACKPOT" in embed.title and "**$59,000**" in embed.description


async def test_a_night_with_only_free_tickets_has_no_prize(setup):
    service, economy, now = setup
    await service.daily_ticket(1)
    await service.use_free(1, 1)
    now[0] = DAY + timedelta(days=1)
    [result] = await service.draw_due()
    assert result.draw.total == 0
    assert await economy.wallet(1) == 200_000
    assert result.jackpot_now == rules.JACKPOT_START + rules.JACKPOT_GROWTH
    embed = draw_embed(result)
    assert embed.title.endswith("No lottery winner tonight")
    assert "No prize" in last_draw_text(result.draw)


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
    assert not panel.use_one.disabled and panel.use_all.disabled  # only 1 saved
    await panel.use_one.callback(i := FakeInteraction())
    assert i.edits[-1]["embed"].description.startswith("✅ You've put **1** free")
    assert panel.use_one.disabled  # none left
    await panel.buy_ten.callback(i := FakeInteraction())
    embed = i.edits[-1]["embed"]
    assert embed.description.startswith("✅ You've bought **10** ticket(s)")
    fields = {f.name: f.value for f in embed.fields}
    assert fields["🏆 Tonight's prize"].startswith("**$9,000**")
    assert "The bot adds $10,000 once 2 players buy" in fields["🏆 Tonight's prize"]
    assert fields["💎 Jackpot"].startswith("**$50,000**")
    assert fields["🎯 Yours"].startswith("**11** ticket(s) (1 free) • 100.0%")

    await panel.buy(i := FakeInteraction(), 0)
    assert i.edits[-1]["embed"].description.startswith("❌ Type a number")
