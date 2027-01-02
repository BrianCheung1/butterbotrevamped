"""One player's blackjack run for a day (decision 0020), with no Discord or
database code: HANDS hands from START_CHIPS chips, on the day's deal.

A run is saved as its list of moves ("b:100", "h", "s", ...). The deal comes
from the day's seed, so replaying the moves always gives the same run: nothing
else needs saving, and a restart loses nothing.
"""

from dataclasses import asdict, dataclass

from butterbot.features.dailygames import rules
from butterbot.features.gambling import rules as cards
from butterbot.features.gambling.blackjack import BlackjackGame


class Refused(ValueError):
    """A move the run doesn't allow now: the page is told why."""


@dataclass(frozen=True)
class HandShown:
    cards: list[str]
    value: int
    bet: int
    active: bool
    result: str | None = None
    net: int | None = None


class BlackjackRun:
    def __init__(self, key: bytes, day: str, actions: list[str] = ()) -> None:
        self.key, self.day = key, day
        self.chips = rules.START_CHIPS
        self.played = 0  # hands finished
        self.game: BlackjackGame | None = None  # the hand in play
        self.last: BlackjackGame | None = None  # the hand just finished
        self.actions: list[str] = []
        for action in actions:
            self.apply(action)

    @property
    def done(self) -> bool:
        return self.game is None and (
            self.played >= rules.HANDS or self.chips < rules.MIN_BET
        )

    @property
    def phase(self) -> str:
        """ "bet" (waiting for the next bet), "play" (a hand in play) or "done"."""
        if self.game is not None:
            return "play"
        return "done" if self.done else "bet"

    def apply(self, action: str) -> None:
        """Bet ("b:<amount>") or make a move; Refused if it isn't allowed now."""
        if not isinstance(action, str) or len(self.actions) >= rules.MAX_ACTIONS:
            raise Refused("That move isn't allowed now.")
        if action.startswith("b:"):
            action = f"b:{self._bet(action[2:])}"  # saved without leading zeros
        else:
            self._move(action)
        self.actions.append(action)

    def _bet(self, text: str) -> int:
        if self.phase == "done":
            raise Refused("That run is over. A new deal comes at midnight.")
        if self.phase != "bet":
            raise Refused("Finish this hand first.")
        amount = int(text) if text.isascii() and text.isdigit() else 0
        if not rules.MIN_BET <= amount <= self.chips:
            raise Refused(f"Bet from {rules.MIN_BET} to {self.chips:,} chips.")
        player, dealer = rules.piles(self.key, self.day, self.played)
        # The rng only refills a pile, which a 312-card pile never needs.
        rng = rules.rng_for(self.key, self.day, self.played, "spare")
        self.game = BlackjackGame(amount, rng, deck=player, dealer_deck=dealer)
        if self.game.ends_at_deal:
            self.game.settle_natural()
        self._settle_if_done()
        return amount

    def _move(self, move: str) -> None:
        game = self.game
        if game is None or move not in rules.MOVES:
            raise Refused("That move isn't allowed now.")
        if move in ("d", "p") and game.staked + game.extra_cost > self.chips:
            raise Refused("You don't have the chips for that.")
        allowed = {
            "h": game.can_hit,
            "s": lambda: True,
            "d": game.can_double,
            "p": game.can_split,
            "f": game.can_fold,
        }[move]()
        if not allowed:
            raise Refused("That move isn't allowed now.")
        getattr(game, rules.MOVES[move])()
        self._settle_if_done()

    def _settle_if_done(self) -> None:
        if self.game is None or not self.game.done:
            return
        self.chips += self.game.net
        self.played += 1
        self.last, self.game = self.game, None

    # ---------------- What the page shows ----------------

    def can(self) -> dict[str, bool]:
        """Which moves the page's buttons allow."""
        game = self.game
        if game is None:
            return dict.fromkeys(rules.MOVES.values(), False)
        room = game.staked + game.extra_cost <= self.chips
        return {
            "hit": game.can_hit(),
            "stand": True,
            "double": game.can_double() and room,
            "split": game.can_split() and room,
            "fold": game.can_fold(),
        }

    def shown(self) -> dict:
        """The run as the page draws it. The dealer's second card stays hidden
        while a hand is in play: the page never gets a card before it's shown."""
        game = self.game or self.last
        table = None
        if game is not None:
            playing = self.game is not None
            results = [] if playing else game.results
            hands = [
                asdict(
                    HandShown(
                        hand,
                        cards.hand_value(hand),
                        bet,
                        playing and i == game.current,
                        results[i].text if i < len(results) else None,
                        results[i].net if i < len(results) else None,
                    )
                )
                for i, (hand, bet) in enumerate(zip(game.hands, game.bets, strict=True))
            ]
            dealer = game.dealer[:1] + ["?"] if playing else game.dealer
            table = {
                "hands": hands,
                "dealer": dealer,
                "dealer_value": None if playing else cards.hand_value(game.dealer),
                "net": None if playing else game.net,
            }
        return {
            "phase": self.phase,
            "hand": min(self.played + (self.phase != "done"), rules.HANDS),
            "hands": rules.HANDS,
            "chips": self.chips,
            "min_bet": rules.MIN_BET,
            "start": rules.START_CHIPS,
            "table": table,
            "can": self.can(),
        }
