"""The daily lottery's rules, with no Discord or database code.

A jackpot lottery. Each ticket has a 1 in WIN_ODDS chance to hit at midnight
UTC. Anyone who hits takes the jackpot (split by winning tickets if more than
one hits). Most nights nobody does, and the jackpot rolls over.

JACKPOT_SHARE_PERCENT of every ticket's price goes into the jackpot, so it
grows each day people play. The rest leaves the economy. When the jackpot is
won it resets to JACKPOT_START, the only money the bot puts in.

Where the money goes: each paid ticket removes
TICKET_PRICE * (100 - JACKPOT_SHARE_PERCENT)% ($500), while the bot only adds
JACKPOT_START / WIN_ODDS per ticket on average ($500) through the resets. So
on average the lottery puts back what tickets take out, however busy it gets:
it moves money from ticket buyers to winners.

Each /daily gives one free ticket, saved until the player uses it in /lottery
(up to MAX_FREE_PER_DRAW in one draw). Free tickets can hit too but add nothing
to the jackpot. They create no money: they only change who wins it.
"""

import random
from datetime import datetime

TICKET_PRICE = 1_000
MAX_TICKETS = 100  # bought per player per draw; free tickets are extra
MAX_FREE_PER_DRAW = 10  # saved free tickets a player can use in one draw
WIN_ODDS = 500  # each ticket has a 1 in 500 chance
JACKPOT_SHARE_PERCENT = 50  # of each ticket's price; the rest leaves the economy
JACKPOT_START = 250_000  # what the jackpot resets to once it's won, and its least


KEEP_ACTIVITY_DAYS = 7  # the panel only shows tonight's; a week is plenty


def draw_date(now: datetime) -> str:
    """The draw a ticket bought now goes into: today's (UTC) date."""
    return now.date().isoformat()


def jackpot_cut(tickets: int) -> int:
    """How much buying these tickets adds to the jackpot."""
    return tickets * TICKET_PRICE * JACKPOT_SHARE_PERCENT // 100


def chance(tickets: int) -> float:
    """The chance at least one of these tickets hits."""
    return 1 - (1 - 1 / WIN_ODDS) ** tickets


def winning_tickets(
    entries: list[tuple[int, int]], rng: random.Random
) -> dict[int, int]:
    """Roll every ticket. {user_id: tickets that hit}, only for those who hit."""
    hits = {}
    for user_id, tickets in entries:
        won = sum(1 for _ in range(tickets) if rng.randrange(WIN_ODDS) == 0)
        if won:
            hits[user_id] = won
    return hits


def split(jackpot: int, hits: dict[int, int]) -> dict[int, int]:
    """Share the jackpot by winning tickets. The leftover from rounding goes to
    whoever hit the most."""
    total = sum(hits.values())
    shares = {user_id: jackpot * n // total for user_id, n in hits.items()}
    if shares:
        top = max(hits, key=hits.get)
        shares[top] += jackpot - sum(shares.values())
    return shares


def can_use_free(saved: int, used: int, wanted: int) -> int:
    """How many of `wanted` saved free tickets can go into this draw."""
    return max(0, min(wanted, saved, MAX_FREE_PER_DRAW - used))


def can_buy(owned: int, wanted: int) -> int:
    """How many of `wanted` tickets fit under the limit."""
    return max(0, min(wanted, MAX_TICKETS - owned))


def room(paid: int, wallet: int) -> tuple[int, int]:
    """(tickets left to buy today, tickets the wallet pays for)."""
    return can_buy(paid, MAX_TICKETS), wallet // TICKET_PRICE
