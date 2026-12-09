"""Heist odds and messages, with no Discord or database code."""

COUNTDOWN = 60  # seconds to join
ANNOUNCE_AT = {60, 30, 10, 5, 4, 3, 2, 1}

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


def win_chance(players: int) -> float:
    """35% alone, 5% more per extra player, up to 55%."""
    return min(0.35 + 0.05 * (players - 1), 0.55)


def parse_bet(text: str) -> int | None:
    text = text.strip()
    return int(text) if text.isdigit() else None
