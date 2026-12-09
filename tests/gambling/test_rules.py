import random

import pytest

from butterbot.features.gambling import rules as r


@pytest.mark.parametrize(
    ("hand", "value"),
    [
        (["10", "K"], 20),
        (["A", "K"], 21),
        (["A", "A"], 12),
        (["A", "A", "9"], 21),
        (["A", "5", "K"], 16),
        (["K", "Q", "5"], 25),
    ],
)
def test_hand_value(hand, value):
    assert r.hand_value(hand) == value


def test_soft_17_and_blackjack():
    assert r.is_soft_17(["A", "6"]) and not r.is_soft_17(["10", "7"])
    assert r.is_blackjack(["A", "Q"]) and not r.is_blackjack(["7", "7", "7"])


def test_split_compares_rank_value():
    assert r.can_split_cards(["K", "10"]) and r.can_split_cards(["8", "8"])
    assert not r.can_split_cards(["A", "K"])


@pytest.mark.parametrize(
    ("player", "dealer", "net", "text"),
    [
        (["K", "Q", "5"], ["10", "7"], -100, r.HandOutcome.BUST.value),
        (["10", "9"], ["K", "Q", "5"], 100, r.HandOutcome.WIN.value),
        (["10", "9"], ["10", "8"], 100, r.HandOutcome.WIN.value),
        (["A", "K"], ["10", "9"], 150, r.HandOutcome.BLACKJACK.value),
        (["10", "7"], ["10", "8"], -100, r.HandOutcome.LOSS.value),
        (["10", "8"], ["9", "9"], 0, r.HandOutcome.PUSH.value),
        (["A", "K"], ["A", "Q"], 0, r.HandOutcome.BLACKJACK_PUSH.value),
    ],
)
def test_hand_outcome(player, dealer, net, text):
    result = r.hand_outcome(player, dealer, 100)
    assert (result.net, result.text) == (net, text)


def test_slots_line_pays_double():
    board = ["🍎", "🍎", "🍎", "🍊", "🍋", "🍇", "🍓", "🍊", "🍋"]
    out = r.judge_slots(board)
    assert (out.kind, out.multiplier, out.net(100)) == ("line", 2, 200)


@pytest.mark.parametrize(
    ("spots", "multiplier"),
    [([0, 5, 7], 1), ([0, 2, 5, 7], 5), ([0, 2, 3, 5, 7], 35)],
)
def test_slots_special_fruits(spots, multiplier):
    # Cherries placed so no three of them share a line.
    board = ["🍎", "🍊", "🍋", "🍇", "🍓", "🍎", "🍊", "🍋", "🍇"]
    for spot in spots:
        board[spot] = "🍒"
    out = r.judge_slots(board)
    assert (out.kind, out.fruit, out.fruit_count) == ("fruits", "🍒", len(spots))
    assert out.net(100) == 100 * multiplier


def test_slots_no_match_loses_the_bet():
    board = ["🍎", "🍊", "🍋", "🍇", "🍓", "🍎", "🍊", "🍋", "🍇"]
    out = r.judge_slots(board)
    assert (out.won, out.net(100)) == (False, -100)


def test_roll_results():
    assert (r.roll_net(60, 40, 10), r.roll_net(40, 60, 10), r.roll_net(50, 50, 10)) == (
        10,
        -10,
        0,
    )
    a, b = r.roll(random.Random(1))
    assert 0 <= a <= 100 and 0 <= b <= 100
