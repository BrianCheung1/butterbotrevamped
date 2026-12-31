"""The daily jackpot lottery: tickets and the limit, saved free tickets, the
jackpot growing and rolling over, and draws held once."""

import random
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from butterbot.core.embeds import Color, money
from butterbot.features.economy.errors import InsufficientFunds
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.lottery import rules
from butterbot.features.lottery.repository import (
    Entry,
    FreeTicketLimit,
    LotteryRepository,
    NoFreeTickets,
    TicketLimit,
)
from butterbot.features.lottery.service import LotteryService
from butterbot.features.lottery.views import (
    LotteryPanel,
    daily_line,
    draw_card,
    free_notice,
    how_it_works,
    last_draw_text,
    public_card,
)
from tests.fakes import (
    FakeInteraction,
    FakeUser,
    fill,
    items,
    labels,
    layout_text,
    press,
)

DAY = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
USER = SimpleNamespace(
    id=1, display_name="Tester", display_avatar=SimpleNamespace(url="https://x")
)


class Rigged(random.Random):
    """Decides which ticket rolls hit: the ones whose roll number (counting
    from 0, in player order) is in `hits`."""

    def __init__(self, hits=()):
        super().__init__(0)
        self.hits, self.rolls = set(hits), 0

    def randrange(self, n):
        roll, self.rolls = self.rolls, self.rolls + 1
        return 0 if roll in self.hits else 1


@pytest.fixture
async def setup(db):
    economy = EconomyRepository(db)
    now = [DAY]
    repo = LotteryRepository(db, economy)
    service = LotteryService(repo, Rigged(), lambda: now[0])
    for user_id in (1, 2, 3):
        await economy.set_wallet(user_id, 200_000)
    return service, economy, now


# ---------------- The numbers ----------------


async def test_a_jackpot_below_the_start_is_raised_to_it(setup, db):
    service, _, _ = setup
    await db.connection.execute(
        "INSERT INTO lottery_jackpot (id, amount) VALUES (1, 86500)"
    )
    await db.connection.commit()
    await service.raise_to_start()
    assert await service.jackpot() == rules.JACKPOT_START
    await service.buy(1, 2)  # tonight's tickets stay on top of the start
    assert await service.jackpot() == rules.JACKPOT_START + 1_000
    await db.connection.execute("UPDATE lottery_jackpot SET amount = 60000")
    await db.connection.commit()
    await service.raise_to_start()
    assert await service.jackpot() == rules.JACKPOT_START + 1_000
    await service.raise_to_start()  # already there: left alone
    assert await service.jackpot() == rules.JACKPOT_START + 1_000


def test_each_ticket_adds_half_its_price_to_the_jackpot():
    assert rules.jackpot_cut(1) == 500
    assert rules.jackpot_cut(100) == 50_000


def test_odds():
    assert rules.chance(0) == 0
    assert rules.chance(1) == pytest.approx(1 / 500)
    assert rules.chance(50) == pytest.approx(0.095, abs=0.001)
    rng = random.Random(0)
    hits = sum(len(rules.winning_tickets([(1, 100)], rng)) for _ in range(2_000))
    assert 300 < hits < 430  # about 18% of draws with 100 tickets


def sink_per_ticket() -> float:
    """Money a paid ticket takes out of the economy on average: the half that
    doesn't go into the jackpot, less what the bot adds back through resets."""
    destroyed = rules.TICKET_PRICE - rules.jackpot_cut(1)
    added_back = rules.JACKPOT_START / rules.WIN_ODDS
    return destroyed - added_back


def test_paid_tickets_even_out_and_free_ones_add_about_500():
    assert sink_per_ticket() == 0
    assert rules.JACKPOT_START / rules.WIN_ODDS == 500  # what a free ticket adds


def test_a_split_jackpot_pays_out_all_of_it():
    assert rules.split(100_001, {1: 1, 2: 2}) == {1: 33_333, 2: 66_668}
    assert rules.split(50_000, {}) == {}


def test_how_it_works_uses_the_real_numbers():
    text = how_it_works()
    for part in ("$1,000", "1 in 500", "50%", "/daily", "10 a night", "split"):
        assert part in text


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
    assert "**+1 free ticket** • you now have **12 free tickets** saved" in line
    assert "Tonight's lottery jackpot is" in line


async def test_using_free_tickets_enters_them_without_growing_the_jackpot(setup):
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
    assert (status.mine.free, status.saved) == (10, 2)
    assert status.jackpot == rules.JACKPOT_START
    await service.buy(1, 100)  # free tickets don't use up the buying limit
    status = await service.status(1)
    assert (status.mine.paid, status.mine.tickets) == (100, 110)
    assert await economy.wallet(1) == 100_000
    assert (await service.status(1)).jackpot == rules.JACKPOT_START + 50_000


async def test_claiming_daily_before_the_lottery_still_gets_the_ticket(setup):
    service, economy, now = setup
    assert await service.catch_up_daily_ticket(1) is False  # hasn't claimed
    await economy.claim_daily(1, 2_000, 1, None, DAY - timedelta(hours=2))
    assert await service.catch_up_daily_ticket(1) is True
    assert await service.catch_up_daily_ticket(1) is False  # only once
    assert (await service.status(1)).saved == 1
    now[0] = DAY + timedelta(days=1)  # yesterday's claim doesn't count today
    assert await service.catch_up_daily_ticket(1) is False


async def test_status_shows_jackpot_odds_and_draw_time(setup):
    service, _, _ = setup
    await service.buy(1, 30)
    await service.buy(2, 10)
    status = await service.status(1)
    assert (status.tickets, status.players, status.mine.tickets) == (40, 2, 30)
    assert status.jackpot == rules.JACKPOT_START + 20_000
    assert status.chance == pytest.approx(rules.chance(30))
    assert status.chance_anyone == pytest.approx(rules.chance(40))
    assert status.draws_at == datetime(2026, 12, 11, tzinfo=UTC)


# ---------------- Draws ----------------


async def test_most_nights_nobody_hits_and_the_jackpot_rolls_over(setup):
    service, economy, now = setup
    await service.buy(1, 30)
    await service.daily_ticket(2)
    await service.use_free(2, 1)
    assert await service.draw_due() == []  # the day isn't over yet

    now[0] = DAY + timedelta(days=1, minutes=1)
    [result] = await service.draw_due()
    draw = result.draw
    assert (draw.winners, draw.jackpot, draw.tickets, draw.players) == (
        (),
        265_000,
        31,
        2,
    )
    assert await economy.wallet(1) == 170_000  # nobody paid
    assert result.jackpot_now == 265_000  # rolls over
    assert await service.draw_due() == []  # never drawn twice

    await service.buy(1, 10)  # tomorrow's tickets grow it further
    status = await service.status(1)
    assert (status.tickets, status.jackpot) == (10, 270_000)
    assert (status.carried, status.from_tickets, status.rolled_over) == (
        265_000,
        5_000,
        True,
    )
    shown = layout_text(public_card(status, []))
    assert "$265,000 rolled over + $5,000 from 10 bought tickets tonight" in shown
    assert "Nobody hit the **$265,000** jackpot" in layout_text(draw_card(result))
    assert "rolled over" in last_draw_text(status.last)


async def test_hitting_the_jackpot_pays_it_and_resets_it(setup, db):
    _, economy, now = setup
    service = LotteryService(
        LotteryRepository(db, economy), Rigged(hits={3}), lambda: now[0]
    )
    await service.buy(1, 10)
    await service.buy(2, 10)
    now[0] = DAY + timedelta(days=1)
    [result] = await service.draw_due()
    assert result.draw.winners == ((1, 260_000),)  # roll 3 is player 1's ticket
    assert await economy.wallet(1) == 190_000 + 260_000
    assert result.jackpot_now == rules.JACKPOT_START
    text = layout_text(draw_card(result))
    assert "## 💎 JACKPOT!" in text and "**$260,000**" in text
    last = (await service.status(1)).last
    assert last.winners == ((1, 260_000),) and "<@1>" in last_draw_text(last)


async def test_several_hits_split_the_jackpot(setup, db):
    _, economy, now = setup
    service = LotteryService(
        LotteryRepository(db, economy), Rigged(hits={0, 1, 10}), lambda: now[0]
    )
    await service.buy(1, 10)
    await service.buy(2, 10)
    now[0] = DAY + timedelta(days=1)
    [result] = await service.draw_due()
    assert result.draw.winners == ((1, 173_334), (2, 86_666))
    assert "split" in layout_text(draw_card(result))


async def test_draws_missed_while_offline_are_held_later(setup):
    service, _, now = setup
    await service.buy(1, 5)
    now[0] = DAY + timedelta(days=1)
    await service.buy(2, 5)
    now[0] = DAY + timedelta(days=3)  # offline for two midnights
    results = await service.draw_due()
    assert [r.draw.draw_date for r in results] == ["2026-12-10", "2026-12-11"]
    assert results[-1].jackpot_now == rules.JACKPOT_START + 5_000


# ---------------- The panel ----------------


def button(panel, label: str):
    return next(c for c in items(panel) if getattr(c, "label", None) == label)


async def test_panel_buys_and_updates(setup):
    service, _, _ = setup
    await service.daily_ticket(1)
    panel = LotteryPanel(service, FakeUser(1), await service.status(1))
    panel.redraw()
    assert button(panel, "Buy 10 · $10,000").emoji.name == "🎟️"
    assert not button(panel, "Use 1 free").disabled
    assert button(panel, "Use all free").disabled  # only 1 saved
    assert button(panel, "Use amount…").disabled
    await press(panel, "Use 1 free", i := FakeInteraction())
    assert i.edits[-1]["view"] is panel
    assert "✅ You've put **1 free ticket** into" in layout_text(panel)
    assert button(panel, "Use 1 free").disabled  # none left
    await press(panel, "Buy 10 · $10,000", FakeInteraction())
    shown = layout_text(panel)
    assert "✅ You've bought **10 tickets**" in shown
    assert panel.children[0].accent_colour == Color.SUCCESS
    # Only the player's own numbers: the jackpot is on the public panel.
    assert "Jackpot" not in shown
    assert "🎯 Tonight: **11 tickets** (1 free) • 2.18% chance to hit" in shown
    assert "🛒 Bought today: **10** / 100" in shown
    assert "🎫 Saved free tickets: None" in shown
    assert "💰 Wallet: **$190,000**" in shown

    await panel.buy(FakeInteraction(), 0)
    assert "❌ Type a number" in layout_text(panel)
    assert panel.children[0].accent_colour == Color.FAILURE


async def test_daily_line_when_already_claimed(setup):
    service, _, _ = setup
    await service.daily_ticket(1)
    await service.use_free(1, 1)
    await service.buy(1, 2)
    line = daily_line(await service.status(1), new=False)
    assert "Saved free tickets: **0**" in line
    assert "In tonight's draw: **3 tickets**" in line


async def test_activity_is_kept_for_a_week_of_draws(setup):
    service, _, now = setup
    for days_ago in (10, 7, 6, 0):
        now[0] = DAY - timedelta(days=days_ago)
        await service.buy(1, 1)
    now[0] = DAY
    assert await service.prune_activity() == 1  # only the one from 10 days ago
    assert await service.prune_activity() == 0
    assert len(await service.repo.activity(rules.draw_date(DAY))) == 1


async def test_the_buy_form_says_how_many_you_can_buy(make_lottery):
    _, service, _ = await make_lottery()
    await service.buy(1, 3)
    status = await service.status(1)
    panel = LotteryPanel(service, FakeUser(1), status)
    panel.redraw()
    await press(panel, "Buy amount…", opened := FakeInteraction())
    [modal] = opened.modals
    left = rules.MAX_TICKETS - 3
    afford = status.wallet // rules.TICKET_PRICE
    assert labels(modal) == {
        "How many tickets?": f"You can buy {left} more today • You can afford "
        f"{afford:,} • {money(rules.TICKET_PRICE)} each"
    }
    fill(modal, "count", "2")
    await modal.on_submit(i := FakeInteraction())
    assert i.edits[-1]["view"] is panel
    assert "You've bought **5 tickets**" in layout_text(panel)


async def test_the_player_picks_how_many_free_tickets_to_use(setup):
    service, _, now = setup
    for day in range(5):
        now[0] = DAY + timedelta(days=day)
        await service.daily_ticket(1)
    panel = LotteryPanel(service, FakeUser(1), await service.status(1))
    panel.redraw()
    assert not button(panel, "Use all 5 free").disabled
    await press(panel, "Use amount…", i := FakeInteraction())
    [form] = i.modals
    assert (
        form.count.default == "5" and "You have 5 saved" in form.children[0].description
    )
    fill(form, "count", "3")
    await form.on_submit(FakeInteraction())
    assert (await service.status(1)).saved == 2
    assert "✅ You've put **3 free tickets** into" in layout_text(panel)


async def test_a_bad_number_of_free_tickets_is_refused(setup):
    service, _, _ = setup
    await service.daily_ticket(1)
    notice = await free_notice(service, 1, -1)
    assert not notice.succeeded and "from 1 to" in str(notice)
    assert (await service.status(1)).saved == 1
