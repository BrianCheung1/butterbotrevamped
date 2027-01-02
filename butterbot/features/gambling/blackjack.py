"""One game of blackjack, with no Discord or database code.

The view calls these methods for each button and the service settles money
when `done` turns true. Moves that put more money on the table (double down,
split) report their cost first, so the service can take it before the move.
"""

import random

from butterbot.features.gambling import rules
from butterbot.features.gambling.rules import HandResult


class BlackjackGame:
    MAX_HANDS = 4

    def __init__(
        self,
        bet: int,
        rng: random.Random,
        deck: list[str] | None = None,
        dealer_deck: list[str] | None = None,
    ) -> None:
        self.rng = rng
        # Cards are drawn from the end of the deck. With a dealer_deck the
        # dealer draws only from it, so the player's moves never change the
        # dealer's cards (the Activity's blackjack run, where everyone gets
        # the same deal).
        self.deck = deck if deck is not None else rules.create_deck(rng)
        self.dealer_deck = dealer_deck
        self.original_bet = bet
        self.hands = [[self.draw(), self.draw()]]
        self.dealer = [self.draw_dealer(), self.draw_dealer()]
        self.bets = [bet]
        self.current = 0
        self.first_move_done = [False]
        self.finished = [False]
        self.split_aces = False
        self.folded = False
        self.done = False
        self.results: list[HandResult] = []

    def draw(self) -> str:
        if not self.deck:
            self.deck.extend(rules.create_deck(self.rng))
        return self.deck.pop()

    def draw_dealer(self) -> str:
        if self.dealer_deck is None:
            return self.draw()
        if not self.dealer_deck:
            self.dealer_deck.extend(rules.create_deck(self.rng))
        return self.dealer_deck.pop()

    # ---------------- State ----------------

    @property
    def hand(self) -> list[str]:
        return self.hands[self.current]

    @property
    def staked(self) -> int:
        return sum(self.bets)

    @property
    def net(self) -> int:
        return sum(r.net for r in self.results)

    @property
    def natural(self) -> bool:
        """The opening two cards are a blackjack."""
        return (
            len(self.hands) == 1
            and not self.first_move_done[0]
            and rules.is_blackjack(self.hands[0])
        )

    @property
    def dealer_blackjack(self) -> bool:
        """The dealer peeks under an ace or ten before anyone plays."""
        return rules.is_blackjack(self.dealer)

    @property
    def ends_at_deal(self) -> bool:
        """A blackjack on either side settles the game before any move."""
        return self.natural or self.dealer_blackjack

    def can_hit(self) -> bool:
        return not self.split_aces and not rules.is_blackjack(self.hand)

    def can_double(self) -> bool:
        return (
            len(self.hand) == 2
            and not self.split_aces
            and not rules.is_blackjack(self.hand)
        )

    def can_split(self) -> bool:
        return (
            rules.can_split_cards(self.hand)
            and len(self.hands) < self.MAX_HANDS
            and not self.split_aces
        )

    def can_fold(self) -> bool:
        """Only as the first move, before any split."""
        return len(self.hands) == 1 and not self.first_move_done[0]

    @property
    def extra_cost(self) -> int:
        """Money a double down or split adds to the table."""
        return self.bets[self.current]

    # ---------------- Moves ----------------

    def hit(self) -> None:
        self._check(self.can_hit())
        self.first_move_done[self.current] = True
        self.hand.append(self.draw())
        value = rules.hand_value(self.hand)
        if value >= 21:
            self.finished[self.current] = True
            self._advance()

    def stand(self) -> None:
        self._check(True)
        self.first_move_done[self.current] = True
        self.finished[self.current] = True
        self._advance()

    def double(self) -> None:
        self._check(self.can_double())
        self.first_move_done[self.current] = True
        self.bets[self.current] *= 2
        self.hand.append(self.draw())
        self.finished[self.current] = True
        self._advance()

    def split(self) -> None:
        self._check(self.can_split())
        i = self.current
        first, second = self.hand
        self.hands[i] = [first, self.draw()]
        self.hands.insert(i + 1, [second, self.draw()])
        self.bets.insert(i + 1, self.bets[i])
        self.first_move_done.insert(i + 1, False)
        self.finished.insert(i + 1, False)
        if first == "A":
            self.split_aces = True
        # Move on if the current hand can't be played any more (split aces or
        # a 21). The old code stopped here and the game froze until timeout.
        self._advance(stay_if_playable=True)

    @property
    def fold_cost(self) -> int:
        """Half the bet, rounded up so folding is never free."""
        return (self.bets[0] + 1) // 2

    def fold(self) -> None:
        """Surrender: give up the hand for half the bet. The dealer has already
        peeked, so this is late surrender."""
        self._check(self.can_fold())
        self.folded = True
        lost = self.fold_cost
        self.results = [HandResult(self.hand, -lost, "Folded")]
        self.done = True

    # ---------------- Internals ----------------

    def _check(self, allowed: bool) -> None:
        if self.done or not allowed:
            raise ValueError("That move isn't allowed now.")

    def _advance(self, stay_if_playable: bool = False) -> None:
        if self.split_aces:
            self.finished = [True] * len(self.hands)
        for i, hand in enumerate(self.hands):
            if rules.is_blackjack(hand):
                self.finished[i] = True
        start = self.current if stay_if_playable else self.current + 1
        nxt = next(
            (i for i in range(start, len(self.hands)) if not self.finished[i]), None
        )
        if nxt is not None:
            self.current = nxt
        else:
            self._finish()

    def _finish(self) -> None:
        # The dealer only draws when a hand is still in play: every hand bust
        # has lost already, so the dealer just shows their two cards.
        live = any(rules.hand_value(hand) <= 21 for hand in self.hands)
        while live and (
            rules.hand_value(self.dealer) < 17 or rules.is_soft_17(self.dealer)
        ):
            self.dealer.append(self.draw_dealer())
        self.results = [
            rules.hand_outcome(hand, self.dealer, bet)
            for hand, bet in zip(self.hands, self.bets, strict=True)
        ]
        self.done = True

    def stand_all(self) -> None:
        """Stand on every unfinished hand, e.g. when the player runs out of time."""
        if self.done:
            return
        self.finished = [True] * len(self.hands)
        self._finish()

    def settle_natural(self) -> None:
        """End the game at the deal: player blackjack pays 3:2, dealer blackjack
        takes the original bet, both push."""
        hand = self.hands[0]
        bet = self.original_bet
        if self.natural and self.dealer_blackjack:
            result = HandResult(hand, 0, rules.HandOutcome.BLACKJACK_PUSH.value)
        elif self.natural:
            result = HandResult(
                hand, rules.blackjack_payout(bet), rules.HandOutcome.BLACKJACK.value
            )
        else:
            result = HandResult(hand, -bet, "Dealer has blackjack 😞")
        self.results = [result]
        self.done = True
