"""Game log and records: streaks, biggest win/loss, sessions, the 7-day trend."""

import random
from datetime import UTC, datetime, timedelta

import pytest

from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.gambling import records as r
from butterbot.features.gambling.records import GameRecords, Progress
from butterbot.features.gambling.repository import GamblingRepository
from butterbot.features.gambling.service import GamblingService
from butterbot.features.gambling.views import progress_lines
from butterbot.features.heist.repository import HeistRepository

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def test_streaks_ignore_ties():
    assert [r.next_streak(s, n) for s, n in
            [(0, 5), (2, 5), (-3, 5), (0, -5), (-2, -5), (4, -5), (3, 0), (-2, 0)]
            ] == [1, 3, 1, -1, -3, -1, 3, -2]  # fmt: skip


def test_first_win_and_loss_set_records_without_announcing():
    new, broken = r.update({}, 500)
    assert new["biggest_win"] == 500 and broken == []
    new, broken = r.update({}, -200)
    assert new["biggest_loss"] == 200 and broken == []


def test_beating_a_record_is_announced():
    rec = {"biggest_win": 500, "biggest_loss": 100, "streak": 0}
    assert r.update(rec, 501)[1] == ["biggest_win"]
    assert r.update(rec, 500)[1] == []
    assert r.update(rec, -101)[1] == ["biggest_loss"]


def test_longest_streak_is_announced_from_three():
    rec = {"streak": 2, "best_win_streak": 2, "biggest_win": 10**9}
    new, broken = r.update(rec, 1)
    assert new["best_win_streak"] == 3 and broken == ["best_win_streak"]
    # A first-ever streak isn't "new": there was nothing to beat.
    assert r.update({"streak": 2, "biggest_win": 10**9}, 1)[1] == []


def test_session_runs_back_to_a_half_hour_gap():
    games = [(NOW - timedelta(minutes=m), n) for m, n in
             [(1, 100), (20, -50), (45, 10), (80, 999)]]  # fmt: skip
    assert r.session(games, NOW) == (60, 3)
    assert r.session([(NOW - timedelta(hours=1), 5)], NOW) == (0, 0)


def test_daily_nets_oldest_first():
    games = [(NOW, 10), (NOW - timedelta(days=1), -5), (NOW, 1),
             (NOW - timedelta(days=9), 1000)]  # fmt: skip
    assert r.daily_nets(games, NOW, days=3) == [0, -5, 11]


def test_progress_lines():
    assert progress_lines(Progress()) == ""
    assert progress_lines(Progress(1, 100, 1)) == ""
    text = progress_lines(Progress(3, 12_400, 8, ["biggest_win"]))
    assert text == ("🔥 3 wins in a row • Session: +$12,400 over 8 games\n"
                    "🏆 **New biggest win!**")  # fmt: skip
    assert progress_lines(Progress(-2, -50, 2)).startswith("🧊 2 losses in a row")


@pytest.fixture
async def economy(db):
    return EconomyRepository(db)


@pytest.fixture
async def service(db, economy):
    return GamblingService(GamblingRepository(db, economy), economy, random.Random(7))


async def test_games_are_logged_with_bet_and_net(service, economy, db):
    await economy.set_wallet(1, 100_000)
    rounds = [await service.play_roll(1, 1_000) for _ in range(6)]
    rounds += [await service.play_slots(1, 500) for _ in range(4)]
    async with db.connection.execute(
        "SELECT game, bet, net FROM game_log WHERE user_id = 1 ORDER BY id"
    ) as cursor:
        log = [tuple(row) for row in await cursor.fetchall()]
    assert log == [
        ("roll" if i < 6 else "slots", rnd.bet, rnd.net) for i, rnd in enumerate(rounds)
    ]
    rec = await GameRecords(db).get(1)
    assert rec["games"] == 10 and rec["wagered"] == 8_000
    assert rec["biggest_win"] == max(0, *(x.net for x in rounds))
    last = rounds[-1].progress
    assert last.session_games == 10
    assert last.session_net == sum(x.net for x in rounds)


async def test_blackjack_logs_the_whole_stake(service, economy, db):
    await economy.set_wallet(1, 10_000)
    table = await service.start_blackjack(1, 1_000)
    if not table.game.done:
        table.game.stand_all()
    rnd = await service.settle_blackjack(table)
    async with db.connection.execute("SELECT game, bet, net FROM game_log") as c:
        assert tuple(await c.fetchone()) == ("blackjack", rnd.bet, rnd.net)


async def test_heists_are_logged(db, economy):
    bets = GamblingRepository(db, economy)
    heist = HeistRepository(db, economy, bets)
    await economy.set_wallet(1, 5_000)
    bet_id = await heist.place(1, 2_000)
    await heist.settle(bet_id, 1, True, 2_000)
    rec = await bets.records.get(1)
    assert rec["biggest_win"] == 2_000 and rec["biggest_win_game"] == "heist"


async def test_log_keeps_thirty_days(db):
    records = GameRecords(db)
    await records.record(1, "roll", 10, 10, now=NOW - timedelta(days=40))
    await records.record(1, "roll", 10, -10, now=NOW)
    assert len(await records.recent(1, NOW - timedelta(days=100))) == 1
    assert (await records.get(1))["games"] == 2  # records outlive the log
