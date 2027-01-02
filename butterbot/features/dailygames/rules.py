"""The Activity's daily games (decision 0020), with no Discord or database code:
which day it is, the day's secret deal, and the streak of days played.

Everyone gets the same deal each day: the cards come from a seed made from the
day and a secret only the server knows, so nobody can work them out ahead.
"""

import hashlib
import hmac
import random
from datetime import date, datetime, timedelta

from butterbot.features.gambling import rules as cards

BLACKJACK = "blackjack"  # the game's name in activity_scores
HANDS = 5  # hands in one run
START_CHIPS = 1000
MIN_BET = 10  # a run ends early once the chips left can't cover this
# A run still open at midnight can be finished this long into the new day:
# it counts for the day it started on.
GRACE = timedelta(minutes=10)
BOARD_SIZE = 10  # rows a board shows (and your own row below them)
# Moves a run can take, at most: each hand can split into 4 and hit many times.
MAX_ACTIONS = 300

# One letter for each move, as a run's moves are saved ("b:100" is a bet).
MOVES = {"h": "hit", "s": "stand", "d": "double", "p": "split", "f": "fold"}


def day_of(moment: datetime) -> str:
    """The UTC day a moment is on, as saved: 2027-01-02."""
    return moment.date().isoformat()


def previous_day(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def week_start(day: str) -> str:
    """The Monday of the week a day is in: "This week" counts from it."""
    d = date.fromisoformat(day)
    return (d - timedelta(days=d.weekday())).isoformat()


def in_grace(now: datetime) -> bool:
    """True in the first minutes of a day, when yesterday's run may finish."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return now - midnight < GRACE


def deal_key(secret: str) -> bytes:
    """The key the day's deals are made from, out of a secret in .env. The
    secret itself is never used as a seed, so the deals give nothing of it away."""
    return hmac.new(secret.encode(), b"butterbot daily deals", hashlib.sha256).digest()


def rng_for(key: bytes, *parts: object) -> random.Random:
    label = ":".join(str(p) for p in parts).encode()
    seed = hmac.new(key, label, hashlib.sha256).digest()
    return random.Random(int.from_bytes(seed, "big"))


def piles(key: bytes, day: str, hand: int) -> tuple[list[str], list[str]]:
    """The player's and the dealer's shuffled piles for one hand of a day's run.
    Each hand has its own, so hand 2 starts the same for everyone whatever
    they did in hand 1, and the dealer's pile is apart from the player's, so
    hitting or standing never changes the dealer's cards."""
    player = cards.create_deck(rng_for(key, day, hand, "player"))
    dealer = cards.create_deck(rng_for(key, day, hand, "dealer"))
    return player, dealer


def streak(days: list[str], today: str) -> int:
    """Days in a row with a finished run, counting back from today (or from
    yesterday, when today's isn't played yet). `days`: finished days, newest
    first."""
    if not days:
        return 0
    expected = today if days[0] == today else previous_day(today)
    count = 0
    for day in days:
        if day != expected:
            break
        count += 1
        expected = previous_day(expected)
    return count
