"""Heist odds and messages, with no Discord or database code."""

COUNTDOWN = 60  # seconds to join

WIN_MESSAGES = [
    "escaped the cops with a fat stack!",
    "made it out with the loot and lived to tell the tale!",
    "ran off with the cash and never looked back!",
]
LOSE_MESSAGES = [
    "was caught by the guards trying to make a quick getaway!",
    "fumbled the bag and got busted!",
    "tripped the alarm and got caught red-handed!",
    "was too slow and got arrested by the cops!",
]


# Each player escapes on their own roll and winners double their bet, so the
# expected return is 2 * chance - 1: kept below zero at every crew size.
BASE_CHANCE = 0.30
PER_CREW = 0.04
MAX_CHANCE = 0.48
# Only bets this big count toward the crew bonus, so 1-coin alts can't raise
# everyone's odds.
CREW_MIN_BET = 1_000


def win_chance(crew: int) -> float:
    """30% alone, 4% more per extra crew member, up to 48% (from 6 crew)."""
    return min(BASE_CHANCE + PER_CREW * (max(crew, 1) - 1), MAX_CHANCE)


def crew_size(bets: list[int]) -> int:
    """Players whose bet counts toward the crew bonus."""
    return sum(1 for bet in bets if bet >= CREW_MIN_BET)


def parse_bet(text: str) -> int | None:
    """A whole number, allowing 1,000 or 1_000 style separators."""
    text = text.strip().replace(",", "").replace("_", "")
    if not text.isascii() or not text.isdigit():
        return None
    return int(text)
