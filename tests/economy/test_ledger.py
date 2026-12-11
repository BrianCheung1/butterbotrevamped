"""The money ledger: every wallet and bank change is written down, and adds up."""

import random
from datetime import UTC, datetime, timedelta

from butterbot.features.economy import ledger
from butterbot.features.economy.ledger import BANK, WALLET, Reason
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.gambling.repository import GamblingRepository
from butterbot.features.gambling.service import GamblingService
from butterbot.features.heist.repository import HeistRepository
from butterbot.features.lottery.repository import LotteryRepository
from butterbot.features.steal.repository import StealRepository
from butterbot.features.work.repository import WorkRepository
from butterbot.features.work.rules import WorkType
from butterbot.features.work.service import WorkService

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class FixedRng(random.Random):
    def __init__(self, value: float) -> None:
        super().__init__(0)
        self.value = value

    def random(self) -> float:
        return self.value


async def ledger_sums(db, user_id: int) -> dict[str, int]:
    async with db.connection.execute(
        "SELECT account, SUM(change) FROM money_ledger WHERE user_id = ? "
        "GROUP BY account",
        (user_id,),
    ) as cursor:
        return dict(await cursor.fetchall())


async def test_every_kind_of_move_adds_up_to_the_balances(db):
    economy = EconomyRepository(db)
    bets = GamblingRepository(db, economy)
    games = GamblingService(bets, economy, random.Random(3))
    work = WorkService(WorkRepository(db, economy), random.Random(4))
    steal = StealRepository(db, economy)
    lottery = LotteryRepository(db, economy)
    heist = HeistRepository(db, economy, bets)

    await economy.set_wallet(1, 2_000_000, by=99)
    await economy.set_wallet(2, 1_000_000, by=99)
    await economy.claim_daily(1, 5_000, 1, None, NOW)
    for _ in range(5):
        await work.work(1, WorkType.MINING)
    await games.play_roll(1, 1_000)
    await games.play_slots(1, 1_000)
    await economy.transfer(1, 2, 7_000)
    await economy.deposit(1, 50_000)
    await economy.withdraw(1, 20_000)
    await economy.apply_interest()
    await steal.steal(1, 2, FixedRng(0.0), NOW)  # caught
    await steal.steal(2, 1, FixedRng(0.0), NOW + timedelta(days=1))  # caught
    await lottery.buy(1, 2, NOW.date().isoformat(), NOW)
    bet_id = await heist.place(2, 3_000)
    await heist.settle(bet_id, 2, True, 3_000)
    await economy.set_wallet(2, 123, by=99)
    await economy.buy_title(1, "hustler", 1_000)

    for user_id in (1, 2):
        sums = await ledger_sums(db, user_id)
        assert sums.get(WALLET, 0) == await economy.wallet(user_id)
        assert sums.get(BANK, 0) == (await economy.bank(user_id)).balance


async def test_a_gift_names_the_other_player(db):
    economy = EconomyRepository(db)
    await economy.set_wallet(1, 100)
    await economy.transfer(1, 2, 40)
    (sent, *_) = await economy.history(1)
    (got,) = await economy.history(2)
    assert (sent.reason, sent.change, sent.balance, sent.other_id) == (
        Reason.GIVE,
        -40,
        60,
        2,
    )
    assert (got.reason, got.change, got.balance, got.other_id) == (
        Reason.GIVE,
        40,
        40,
        1,
    )


async def test_work_clicks_close_together_share_a_row(db):
    economy = EconomyRepository(db)
    async with db.transaction():
        await economy._ensure(1)
    async with db.transaction():
        for minute in (0, 5, 12):  # each within 10 minutes of the last
            at = NOW + timedelta(minutes=minute)
            await economy.record(1, 10, 10, Reason.WORK, note="mining", at=at)
        await economy.record(1, 10, 10, Reason.WORK, note="fishing", at=at)
        later = at + ledger.MERGE_WITHIN + timedelta(minutes=1)
        await economy.record(1, 10, 10, Reason.WORK, note="fishing", at=later)
    rows = await economy.history(1)
    assert [(r.note, r.change, r.count) for r in rows] == [
        ("fishing", 10, 1),
        ("fishing", 10, 1),
        ("mining", 30, 3),
    ]


async def test_nothing_is_written_for_no_change(db):
    economy = EconomyRepository(db)
    await economy.set_wallet(1, 0)
    assert await economy.history(1) == []


async def test_old_rows_are_pruned_and_the_night_is_saved(db):
    economy = EconomyRepository(db)
    await economy.set_wallet(1, 500)
    await economy.deposit(1, 200)
    assert await economy.prune_ledger(NOW - timedelta(days=1)) == 0
    snap = await economy.take_snapshot(datetime.now(UTC))
    assert (snap.players, snap.wallets, snap.banks) == (1, 300, 200)
    assert (snap.richest_id, snap.richest_total, snap.active) == (1, 500, 1)
    assert await economy.prune_ledger(datetime.now(UTC) + timedelta(days=1)) == 3


async def test_best_streak_is_kept_after_the_streak_breaks(db):
    economy = EconomyRepository(db)
    await economy.set_wallet(1, 0)
    await economy.claim_daily(1, 100, 4, None, NOW)
    state = await economy.daily_state(1)
    await economy.claim_daily(1, 100, 1, state.last_claim, NOW + timedelta(days=3))
    assert (await economy.daily_state(1)).streak == 1
    assert await economy.best_streak(1) == 4


async def test_streaks_from_before_are_counted_as_best(db):
    economy = EconomyRepository(db)
    await economy.set_wallet(1, 0)
    await economy.claim_daily(1, 100, 6, None, NOW)
    await db.connection.execute("UPDATE users SET best_daily_streak = 0")
    await db.connection.commit()
    assert await economy.record_best_streaks() == 1
    assert await economy.record_best_streaks() == 0
    assert await economy.best_streak(1) == 6
