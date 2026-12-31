"""BlackjackGame driven with stacked decks. Cards are listed in draw order:
player, player, dealer, dealer, then any hits."""

import random

import pytest

from butterbot.features.gambling.blackjack import BlackjackGame


def game(*cards, bet=100):
    return BlackjackGame(bet, random.Random(0), deck=list(reversed(cards)))


def test_stand_and_win():
    g = game("10", "9", "10", "7")
    g.stand()
    assert g.done and g.net == 100


def test_dealer_draws_to_17_and_busts():
    g = game("10", "8", "10", "6", "K")
    g.stand()
    assert g.dealer == ["10", "6", "K"] and g.net == 100


def test_dealer_hits_soft_17():
    g = game("10", "8", "A", "6", "2")
    g.stand()
    assert g.dealer == ["A", "6", "2"] and g.net == -100  # 19 beats 18


def test_hit_to_bust_ends_the_game():
    g = game("10", "6", "10", "7", "K")
    g.hit()
    assert g.done and g.net == -100


def test_the_dealer_draws_nothing_once_every_hand_is_bust():
    g = game("10", "6", "10", "5", "K", "9")  # dealer would hit 15
    g.hit()
    assert g.done and g.dealer == ["10", "5"] and g.net == -100


def test_the_dealer_still_plays_for_a_hand_left_after_a_split():
    # Split 8s: 8,3 hits K (21); 8,9 hits K (bust). Dealer 10,6 still hits 5.
    g = game("8", "8", "10", "6", "3", "9", "K", "K", "5")
    g.split()
    g.hit()
    g.hit()
    assert g.done and g.dealer == ["10", "6", "5"]


def test_push():
    g = game("10", "8", "10", "8")
    g.stand()
    assert g.net == 0


def test_natural_pays_three_to_two():
    g = game("A", "K", "10", "7")
    assert g.natural
    g.settle_natural()
    assert g.net == 150


def test_natural_against_dealer_blackjack_pushes():
    g = game("A", "K", "A", "Q")
    g.settle_natural()
    assert g.net == 0


def test_double_down_doubles_the_bet_and_draws_one():
    g = game("5", "6", "10", "7", "10")
    assert g.extra_cost == 100
    g.double()
    assert g.done and g.bets == [200] and g.net == 200


def test_split_plays_two_hands():
    g = game("8", "8", "10", "7", "3", "10", "K")
    g.split()  # hands: 8,3 and 8,10
    assert len(g.hands) == 2 and g.current == 0 and not g.done
    g.hit()  # 8,3,K = 21 -> next hand
    assert g.current == 1
    g.stand()
    assert g.done and [r.net for r in g.results] == [100, 100]


def test_split_aces_finishes_instead_of_freezing():
    # The old view disabled every button here and the game timed out as a loss.
    g = game("A", "A", "10", "7", "9", "K")
    g.split()
    assert g.done
    # A,9 = 20 wins; A,K = 21 after a split pays even money.
    assert [r.net for r in g.results] == [100, 100]


def test_split_into_21_moves_to_the_next_hand():
    g = game("K", "K", "10", "7", "A", "5")
    g.split()  # K,A = 21 is finished, K,5 is played next
    assert not g.done and g.current == 1


@pytest.mark.parametrize(("bet", "lost"), [(100, 50), (15, 8), (1, 1)])
def test_fold_loses_half_rounded_up(bet, lost):
    g = game("10", "6", "10", "7", bet=bet)
    g.fold()
    assert g.done and g.net == -lost


def test_fold_is_refused_after_a_split_or_a_move():
    g = game("8", "8", "10", "7", "2", "3")
    g.split()
    assert not g.can_fold()
    with pytest.raises(ValueError):
        g.fold()
    g2 = game("5", "6", "10", "7", "2")
    g2.hit()
    assert not g2.can_fold()


# ---------------- Casino rules ----------------


def test_dealer_stands_on_hard_17_with_an_ace():
    # A+6+10 is a hard 17: the old code treated any 17 with an ace as soft.
    g = game("10", "8", "A", "6", "10", "5")
    g.stand()
    assert g.dealer == ["A", "6", "10"] and g.net == 100


def test_dealer_blackjack_ends_the_game_at_the_deal():
    g = game("10", "9", "A", "K")
    assert g.ends_at_deal and not g.natural
    g.settle_natural()
    assert g.done and g.net == -100


def test_natural_pays_three_to_two_in_whole_coins():
    g = game("A", "K", "10", "7", bet=3)
    g.settle_natural()
    assert g.net == 4  # 4.5 rounded down


def test_split_twenty_one_pays_even_money():
    # 10,10 split; first hand draws an ace (two-card 21, not a blackjack).
    g = game("10", "10", "10", "7", "A", "8")
    g.split()
    assert g.current == 1  # the 21 finishes by itself
    g.stand()
    assert [r.net for r in g.results] == [100, 100]


def test_twenty_one_loses_to_dealer_blackjack():
    from butterbot.features.gambling.rules import hand_outcome

    assert hand_outcome(["7", "7", "7"], ["A", "K"], 100).net == -100


def test_stand_all_finishes_the_game():
    g = game("8", "8", "10", "7", "2", "3")
    g.split()
    g.stand_all()
    assert g.done and len(g.results) == 2


def test_fold_costs_half_rounded_up():
    g = game("10", "6", "10", "7", bet=101)
    assert g.fold_cost == 51
    g.fold()
    assert g.net == -51
