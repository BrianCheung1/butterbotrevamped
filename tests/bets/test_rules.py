from datetime import UTC, datetime

import pytest

from butterbot.features.bets import rules
from butterbot.features.bets.rules import Stake

WIN, LOSE = "0", "1"

T0 = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)


def stake(user, side, amount):
    return Stake(user, side, amount, T0)


def test_the_window_stays_between_its_limits():
    assert rules.window(None) == rules.WINDOW
    assert rules.window(1) == rules.WINDOW_MIN and rules.window(60) == rules.WINDOW_MAX


def test_the_pool_shares_the_losers_money_and_pays_it_all_out():
    stakes = [stake(1, WIN, 100), stake(2, WIN, 200), stake(3, LOSE, 301)]
    result = rules.pool(stakes, WIN)
    assert result.winner == WIN and result.refunds == {}
    assert sum(result.payouts.values()) == 601  # nothing made or kept
    assert result.payouts == {1: 200, 2: 401}  # the spare coin to the biggest


def test_no_winner_or_no_one_on_the_other_side_gives_everything_back():
    stakes = [stake(1, WIN, 100), stake(1, WIN, 50), stake(2, WIN, 10)]
    result = rules.pool(stakes, LOSE)
    assert result.payouts == {} and result.refunds == {1: 150, 2: 10}
    assert result.why == "No one bet on that answer"
    assert rules.pool(stakes, None).refunds == {1: 150, 2: 10}
    assert rules.pool([], WIN).refunds == {}


def test_totals_count_money_and_people_per_side():
    stakes = [stake(1, WIN, 100), stake(1, WIN, 50), stake(2, LOSE, 10)]
    assert rules.totals(stakes, {WIN: "Win", LOSE: "Lose"}) == {
        WIN: (150, 1),
        LOSE: (10, 1),
    }


def test_answers_are_one_per_line_without_repeats():
    assert rules.parse_answers(" Atomic \n\nJett\njett\nSage  Main") == {
        "0": "Atomic", "1": "Jett", "2": "Sage Main",
    }  # fmt: skip
    for bad in ("Only one", "a\nb\nc\nd\ne\nf", "a\n" + "x" * 61):
        try:
            rules.parse_answers(bad)
        except rules.BadForm:
            continue
        raise AssertionError(f"{bad!r} was accepted")


def test_minutes_from_the_form():
    assert rules.parse_minutes("") == rules.WINDOW
    assert rules.parse_minutes(" 10 min") == 10 and rules.parse_minutes("2m") == 2
    for bad in ("1", "61", "ten", "-5"):
        with pytest.raises(rules.BadForm):
            rules.parse_minutes(bad)


def test_what_each_side_wins():
    """On top of the stake coming back: the other answers' money per $1."""
    totals = {"0": (1000, 1), "1": (3000, 2), "2": (0, 0)}
    assert rules.wins(totals) == {"0": 3.0, "1": 0.3, "2": None}  # 0.33 rounds down
    assert rules.wins({"0": (500, 1), "1": (0, 0)}) == {"0": 0.0, "1": None}
    # the owner's bet of 2027-01-02: $10,000 on Yes, $5,000 on No
    assert rules.wins({"0": (10_000, 2), "1": (5_000, 1)}) == {"0": 0.5, "1": 2.0}
