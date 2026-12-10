"""The daily lottery's rules, with no Discord or database code.

Tickets bought on a UTC day go into that day's draw, held at the next
midnight UTC. One ticket wins the pot: 90% of what the tickets cost. The other
10% leaves the economy, which keeps money worth something as players get rich.
"""

import random
from datetime import datetime

TICKET_PRICE = 1_000
MAX_TICKETS = 100  # per player per draw, so no one can buy the whole draw
HOUSE_CUT_PERCENT = 10


def draw_date(now: datetime) -> str:
    """The draw a ticket bought now goes into: today's (UTC) date."""
    return now.date().isoformat()


def pot(tickets: int) -> int:
    return tickets * TICKET_PRICE * (100 - HOUSE_CUT_PERCENT) // 100


def chance(mine: int, total: int) -> float:
    return mine / total if total else 0.0


def pick_winner(entries: list[tuple[int, int]], rng: random.Random) -> int:
    """A user id from (user_id, tickets) pairs, weighted by tickets."""
    users = [user_id for user_id, _ in entries]
    return rng.choices(users, weights=[tickets for _, tickets in entries])[0]


def can_buy(owned: int, wanted: int) -> int:
    """How many of `wanted` tickets fit under the limit."""
    return max(0, min(wanted, MAX_TICKETS - owned))
