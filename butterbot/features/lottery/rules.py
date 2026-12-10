"""The daily lottery's rules, with no Discord or database code.

Tickets bought on a UTC day go into that day's draw, held at the next
midnight UTC. Every draw has a winner: one ticket, picked by weight, wins the
nightly prize. That prize is a bonus from the bot plus 90% of what the tickets
cost. The other 10% leaves the economy.

On top of that, each draw has a 1 in JACKPOT_ODDS chance that the winner also
takes the jackpot. If not, nobody gets it and it grows for the next night.

Each player gets one free ticket with /daily. Free tickets can win but put
nothing into the prize.

Why it's worth joining: a paid ticket's average return is
BONUS_PRIZE / tickets - 10% of its price, so it pays to play while fewer than
BONUS_PRIZE / (10% of TICKET_PRICE) = 250 tickets are sold a day. Past that
the lottery takes more than it adds, so it balances itself as it gets popular.
"""

import random
from datetime import datetime

TICKET_PRICE = 1_000
MAX_TICKETS = 100  # bought per player per draw; the free ticket is extra
HOUSE_CUT_PERCENT = 10
BONUS_PRIZE = 25_000  # added by the bot to every draw
JACKPOT_START = 50_000
JACKPOT_GROWTH = 10_000  # added each draw the jackpot isn't won
JACKPOT_ODDS = 20  # 1 in 20 draws


def draw_date(now: datetime) -> str:
    """The draw a ticket bought now goes into: today's (UTC) date."""
    return now.date().isoformat()


def prize(paid_tickets: int) -> int:
    """Tonight's prize: the bot's bonus plus 90% of the ticket money."""
    return BONUS_PRIZE + paid_tickets * TICKET_PRICE * (100 - HOUSE_CUT_PERCENT) // 100


def chance(mine: int, total: int) -> float:
    return mine / total if total else 0.0


def pick_winner(entries: list[tuple[int, int]], rng: random.Random) -> int:
    """A user id from (user_id, tickets) pairs, weighted by tickets."""
    users = [user_id for user_id, _ in entries]
    return rng.choices(users, weights=[tickets for _, tickets in entries])[0]


def jackpot_hit(rng: random.Random) -> bool:
    return rng.randrange(JACKPOT_ODDS) == 0


def next_jackpot(jackpot: int, hit: bool) -> int:
    return JACKPOT_START if hit else jackpot + JACKPOT_GROWTH


def can_buy(owned: int, wanted: int) -> int:
    """How many of `wanted` tickets fit under the limit."""
    return max(0, min(wanted, MAX_TICKETS - owned))
