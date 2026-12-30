from datetime import UTC, datetime, timedelta

from butterbot.features.bets import rules
from butterbot.features.bets.rules import LOSE, WIN, Stake

T0 = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)
MIN = timedelta(minutes=1)


def game(mine: int, theirs: int, me: str = "p1") -> dict:
    return {
        "id": "m1",
        "map": "Ascent",
        "started_at": "2026-12-30T20:03:00.000Z",
        "rounds": {"red": mine, "blue": theirs},
        "players": [{"puuid": me, "team": "Red"}, {"puuid": "x", "team": "Blue"}],
    }


def test_the_window_stays_between_its_limits():
    assert rules.window(None) == rules.WINDOW
    assert rules.window(1) == rules.WINDOW_MIN and rules.window(60) == rules.WINDOW_MAX


def test_a_game_from_just_before_the_bet_still_counts():
    assert rules.counts(T0 - 4 * MIN, T0)
    assert not rules.counts(T0 - 6 * MIN, T0)


def test_outcome_reads_their_teams_rounds():
    assert rules.outcome(game(13, 8), "p1") == (WIN, None)
    assert rules.outcome(game(9, 13), "p1") == (LOSE, None)
    assert rules.outcome(game(12, 12), "p1") == (None, "The game was a draw")
    assert rules.outcome(game(1, 0), "p1") == (None, "The game was remade")
    assert rules.outcome(game(13, 8), "nobody")[0] is None
    assert rules.score(game(13, 8), "p1") == "13-8 on Ascent"


def stake(user, side, amount, at=T0):
    return Stake(user, side, amount, at)


def test_the_pool_shares_the_losers_money_and_pays_it_all_out():
    stakes = [stake(1, WIN, 100), stake(2, WIN, 200), stake(3, LOSE, 301)]
    result = rules.pool(stakes, WIN, T0 + MIN)
    assert result.winner == WIN and result.refunds == {}
    assert sum(result.payouts.values()) == 601  # nothing made or kept
    assert result.payouts == {1: 200, 2: 401}  # the spare coin to the biggest


def test_stakes_after_the_game_started_go_back():
    stakes = [stake(1, WIN, 100), stake(2, LOSE, 100), stake(3, LOSE, 50, T0 + 2 * MIN)]
    result = rules.pool(stakes, WIN, T0 + MIN)
    assert result.payouts == {1: 200} and result.refunds == {3: 50}


def test_no_one_on_the_other_side_gives_everything_back():
    stakes = [stake(1, WIN, 100), stake(1, WIN, 50), stake(2, WIN, 10)]
    result = rules.pool(stakes, LOSE, None)
    assert result.payouts == {} and result.refunds == {1: 150, 2: 10}
    assert rules.pool([], WIN, None).refunds == {}


def test_totals_count_money_and_people_per_side():
    stakes = [stake(1, WIN, 100), stake(1, WIN, 50), stake(2, LOSE, 10)]
    assert rules.totals(stakes) == {WIN: (150, 1), LOSE: (10, 1)}
