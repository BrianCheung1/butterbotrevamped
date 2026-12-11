"""Game rules for roll, slots and blackjack, and the game records (streaks,
biggest win and loss, sessions, the 7-day trend), as plain functions.

Randomness comes from a random.Random passed in, so tests can use a seeded one.
Amounts are the change to the player's money: positive wins, negative loses.
"""

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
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
# Matching special fruits anywhere on the board -> win multiplier. A spin pays
# the better of this and a line. Tuned so slots returns about 96% of bets;
# tests/gambling/test_slots_odds.py counts every board to check it.
FRUIT_REWARDS = {3: 1, 4: 3, 5: 10, 6: 50, 7: 250, 8: 1000, 9: 10000}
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


def has_line(board: list[str]) -> bool:
    return any(board[i] == board[j] == board[k] for i, j, k in WINNING_LINES)


def judge_slots(board: list[str]) -> SlotsOutcome:
    """Pays the better of a line and the special-fruit count."""
    counts = {emoji: board.count(emoji) for emoji in SPECIAL_EMOJIS}
    best = max(counts.values())
    fruit_pay = FRUIT_REWARDS.get(best, 0)
    line = has_line(board)
    if fruit_pay > (LINE_MULTIPLIER if line else 0):
        fruit = next(e for e, c in counts.items() if c == best)
        return SlotsOutcome(board, "fruits", fruit_pay, fruit, best)
    if line:
        return SlotsOutcome(board, "line", LINE_MULTIPLIER)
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


def _total(hand: list[str]) -> tuple[int, bool]:
    """(best total, whether an ace still counts as 11)."""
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
    return value, aces > 0


def hand_value(hand: list[str]) -> int:
    """Best total, counting aces as 11 unless that busts."""
    return _total(hand)[0]


def is_soft_17(hand: list[str]) -> bool:
    """A+6 is soft 17 and the dealer hits it; A+6+10 is a hard 17 and stands."""
    value, soft = _total(hand)
    return value == 17 and soft


def is_blackjack(hand: list[str]) -> bool:
    """21 on two cards."""
    return len(hand) == 2 and hand_value(hand) == 21


def can_split_cards(hand: list[str]) -> bool:
    return len(hand) == 2 and card_rank_value(hand[0]) == card_rank_value(hand[1])


def format_hand(hand: list[str]) -> str:
    return " ".join(EMOJI_MAP.get(card, card) for card in hand)


@dataclass(frozen=True)
class HandResult:
    hand: list[str]
    net: int
    text: str


def blackjack_payout(bet: int) -> int:
    """3:2, in whole coins."""
    return bet * 3 // 2


def hand_outcome(player: list[str], dealer: list[str], bet: int) -> HandResult:
    """How one played hand did against the dealer's finished hand.

    Opening blackjacks are settled before play starts, so a 21 here (including
    two cards after a split) pays 1:1, and loses to a dealer blackjack.
    """
    player_value, dealer_value = hand_value(player), hand_value(dealer)
    if player_value > 21:
        return HandResult(player, -bet, HandOutcome.BUST.value)
    if is_blackjack(dealer):
        return HandResult(player, -bet, HandOutcome.LOSS.value)
    if dealer_value > 21 or player_value > dealer_value:
        return HandResult(player, bet, HandOutcome.WIN.value)
    if player_value < dealer_value:
        return HandResult(player, -bet, HandOutcome.LOSS.value)
    return HandResult(player, 0, HandOutcome.PUSH.value)


# ---------------- Game records ----------------

LOG_DAYS = 30
SESSION_GAP = timedelta(minutes=30)  # a break this long starts a new session
MIN_STREAK_RECORD = 3  # a best streak shorter than this isn't announced
TREND_DAYS = 7


@dataclass
class Progress:
    """What one game did to the player's run: shown on the result embed."""

    streak: int = 0  # +3: three wins in a row; -2: two losses in a row
    session_net: int = 0
    session_games: int = 0
    new_records: list[str] = field(default_factory=list)  # see RECORD_NAMES


RECORD_NAMES = {
    "biggest_win": "biggest win",
    "biggest_loss": "biggest loss",
    "best_win_streak": "longest win streak",
}


def next_streak(streak: int, net: int) -> int:
    """A tie leaves the streak alone; a win or loss extends or restarts it."""
    if net > 0:
        return streak + 1 if streak > 0 else 1
    if net < 0:
        return streak - 1 if streak < 0 else -1
    return streak


def update(rec: dict, net: int) -> tuple[dict, list[str]]:
    """The record row's new values after a game, and the records it broke.

    A record only counts as broken when it beats an earlier one, so a first
    win isn't announced as a "new biggest win".
    """
    streak = next_streak(rec.get("streak", 0), net)
    new = {
        "streak": streak,
        "best_win_streak": max(rec.get("best_win_streak", 0), streak),
        "worst_loss_streak": max(rec.get("worst_loss_streak", 0), -streak),
    }
    broken = []
    if net > rec.get("biggest_win", 0):
        if rec.get("biggest_win", 0) > 0:
            broken.append("biggest_win")
        new["biggest_win"] = net
    if -net > rec.get("biggest_loss", 0):
        if rec.get("biggest_loss", 0) > 0:
            broken.append("biggest_loss")
        new["biggest_loss"] = -net
    best_before = rec.get("best_win_streak", 0)
    if streak > best_before and streak >= MIN_STREAK_RECORD and best_before > 0:
        broken.append("best_win_streak")
    return new, broken


def session(games: list[tuple[datetime, int]], now: datetime) -> tuple[int, int]:
    """(net, games) of the current session. `games` is (played_at, net), newest
    first; the session runs back to the first gap of SESSION_GAP or more."""
    net = count = 0
    later = now
    for played_at, game_net in games:
        if later - played_at >= SESSION_GAP:
            break
        net, count, later = net + game_net, count + 1, played_at
    return net, count


def daily_nets(
    games: list[tuple[datetime, int]], now: datetime, days: int = TREND_DAYS
) -> list[int]:
    """Net per UTC day for the last `days` days, oldest first."""
    today = now.date()
    nets = [0] * days
    for played_at, net in games:
        age = (today - played_at.date()).days
        if 0 <= age < days:
            nets[days - 1 - age] += net
    return nets
