"""Game rules for roll, slots and blackjack as plain functions.

Randomness comes from a random.Random passed in, so tests can use a seeded one.
Amounts are the change to the player's money: positive wins, negative loses.
"""

import random
from dataclasses import dataclass
from enum import Enum


class GameEventType(Enum):
    """The games, by their column prefix in user_game_stats."""

    BLACKJACK = "blackjacks"
    SLOTS = "slots"
    ROLL = "rolls"


# ---------------- Roll ----------------

ROLL_MIN, ROLL_MAX = 0, 100


def roll(rng: random.Random) -> tuple[int, int]:
    """(player, dealer) rolls."""
    return rng.randint(ROLL_MIN, ROLL_MAX), rng.randint(ROLL_MIN, ROLL_MAX)


def roll_result(player: int, dealer: int) -> str:
    return "win" if player > dealer else "loss" if player < dealer else "tie"


def roll_net(player: int, dealer: int, bet: int) -> int:
    return {"win": bet, "loss": -bet, "tie": 0}[roll_result(player, dealer)]


# ---------------- Slots ----------------

SLOT_EMOJIS = ["🍎", "🍊", "🍐", "🍋", "🍉", "🍇", "🍓", "🍒"]
SPECIAL_EMOJIS = ["🍉", "🍒", "🍐"]
# Matching special fruits anywhere on the board -> win multiplier.
FRUIT_REWARDS = {3: 1, 4: 5, 5: 35, 6: 100, 7: 1000, 8: 10000, 9: 100000}
LINE_MULTIPLIER = 2

WINNING_LINES = [
    (0, 1, 2), (3, 4, 5), (6, 7, 8),  # rows
    (0, 3, 6), (1, 4, 7), (2, 5, 8),  # columns
    (0, 4, 8), (2, 4, 6),  # diagonals
]  # fmt: skip


@dataclass(frozen=True)
class SlotsOutcome:
    board: list[str]
    kind: str  # "line", "fruits" or "none"
    multiplier: int  # win = bet * multiplier
    fruit: str | None = None
    fruit_count: int = 0

    @property
    def won(self) -> bool:
        return self.kind != "none"

    def net(self, bet: int) -> int:
        return bet * self.multiplier if self.won else -bet


def spin(rng: random.Random) -> list[str]:
    return rng.choices(SLOT_EMOJIS, k=9)


def judge_slots(board: list[str]) -> SlotsOutcome:
    if any(board[i] == board[j] == board[k] for i, j, k in WINNING_LINES):
        return SlotsOutcome(board, "line", LINE_MULTIPLIER)
    counts = {emoji: board.count(emoji) for emoji in SPECIAL_EMOJIS}
    best = max(counts.values())
    if best >= 3:
        fruit = next(e for e, c in counts.items() if c == best)
        return SlotsOutcome(board, "fruits", FRUIT_REWARDS[best], fruit, best)
    return SlotsOutcome(board, "none", 1)


def format_board(board: list[str]) -> str:
    return "\n".join(" ".join(board[i : i + 3]) for i in range(0, 9, 3))


# ---------------- Blackjack cards ----------------

RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
DECKS = 24

EMOJI_MAP = {
    "A": ":a:", "2": ":two:", "3": ":three:", "4": ":four:", "5": ":five:",
    "6": ":six:", "7": ":seven:", "8": ":eight:", "9": ":nine:",
    "10": ":keycap_ten:", "J": ":regional_indicator_j:",
    "Q": ":regional_indicator_q:", "K": ":regional_indicator_k:",
}  # fmt: skip


class HandOutcome(Enum):
    WIN = "Won! 🎉"
    LOSS = "Lost 😞"
    BUST = "Busted! 💥"
    PUSH = "Push 🤝"
    BLACKJACK = "Blackjack! 🎉 Won"
    BLACKJACK_PUSH = "Push - Both Blackjack! 🤝"


def create_deck(rng: random.Random) -> list[str]:
    deck = RANKS * DECKS
    rng.shuffle(deck)
    return deck


def card_rank_value(card: str) -> int:
    """Value for comparing cards when splitting: faces are 10, ace is 1."""
    if card in ("J", "Q", "K"):
        return 10
    return 1 if card == "A" else int(card)


def hand_value(hand: list[str]) -> int:
    """Best total, counting aces as 11 unless that busts."""
    value = aces = 0
    for card in hand:
        if card in ("J", "Q", "K"):
            value += 10
        elif card == "A":
            value += 11
            aces += 1
        else:
            value += int(card)
    while value > 21 and aces:
        value -= 10
        aces -= 1
    return value


def is_soft_17(hand: list[str]) -> bool:
    return hand_value(hand) == 17 and "A" in hand


def is_blackjack(hand: list[str]) -> bool:
    """21 on two cards."""
    return len(hand) == 2 and hand_value(hand) == 21


def is_bust(hand: list[str]) -> bool:
    return hand_value(hand) > 21


def can_split_cards(hand: list[str]) -> bool:
    return len(hand) == 2 and card_rank_value(hand[0]) == card_rank_value(hand[1])


def format_hand(hand: list[str]) -> str:
    return " ".join(EMOJI_MAP.get(card, card) for card in hand)


@dataclass(frozen=True)
class HandResult:
    hand: list[str]
    net: int
    text: str


def hand_outcome(player: list[str], dealer: list[str], bet: int) -> HandResult:
    """How one hand did against the dealer's finished hand."""
    player_value, dealer_value = hand_value(player), hand_value(dealer)
    if player_value > 21:
        return HandResult(player, -bet, HandOutcome.BUST.value)
    if dealer_value > 21 or player_value > dealer_value:
        if is_blackjack(player):
            return HandResult(player, int(bet * 1.5), HandOutcome.BLACKJACK.value)
        return HandResult(player, bet, HandOutcome.WIN.value)
    if player_value < dealer_value:
        return HandResult(player, -bet, HandOutcome.LOSS.value)
    if is_blackjack(player) and is_blackjack(dealer):
        return HandResult(player, 0, HandOutcome.BLACKJACK_PUSH.value)
    return HandResult(player, 0, HandOutcome.PUSH.value)
