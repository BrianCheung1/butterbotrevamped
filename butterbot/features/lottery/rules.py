"""The daily lottery's rules, with no Discord or database code.

Tickets bought on a UTC day go into that day's draw, held at the next
midnight UTC. One ticket, picked by weight, wins the nightly prize: 90% of what
the tickets cost, plus a bonus from the bot of BONUS_PER_BUYER for each player
who bought a ticket (up to BONUS_MAX), once at least BONUS_MIN_BUYERS players
buy. The other 10% leaves the economy.

On top of that, each draw has a 1 in JACKPOT_ODDS chance that the winner also
takes the jackpot. If not, nobody gets it and it grows for the next night.

Each /daily gives one free ticket, saved until the player uses it in /lottery
(up to MAX_FREE_PER_DRAW in one draw). Free tickets can win but put nothing into
the prize.

Why it's worth joining: a paid ticket's average return is
bonus / tickets - 10% of its price. The bonus grows with the number of
players buying, not with tickets, so several players buying a few tickets each
come out ahead. Someone buying alone gets no bonus, so they always lose 10%
(they still get the jackpot roll): buying alone isn't free money. That
stops the richest player farming the bonus, and every new buyer raises the
prize for everyone. Once lots of tickets are sold the lottery takes more than
it adds, so it balances itself as it gets popular.
"""

import random
from datetime import datetime

TICKET_PRICE = 1_000
MAX_TICKETS = 100  # bought per player per draw; free tickets are extra
MAX_FREE_PER_DRAW = 10  # saved free tickets a player can use in one draw
HOUSE_CUT_PERCENT = 10
BONUS_PER_BUYER = 5_000  # the bot adds this for each player who bought a ticket
BONUS_MAX = 25_000
BONUS_MIN_BUYERS = 2  # no bonus for a player buying alone
JACKPOT_START = 50_000
JACKPOT_GROWTH = 10_000  # added each draw the jackpot isn't won
JACKPOT_ODDS = 20  # 1 in 20 draws


def draw_date(now: datetime) -> str:
    """The draw a ticket bought now goes into: today's (UTC) date."""
    return now.date().isoformat()


def bonus(buyers: int) -> int:
    """The bot's part of the prize: more for each player who bought a ticket,
    once enough players buy."""
    if buyers < BONUS_MIN_BUYERS:
        return 0
    return min(BONUS_PER_BUYER * buyers, BONUS_MAX)


def prize(paid_tickets: int, buyers: int) -> int:
    """Tonight's prize: 90% of the ticket money plus the bot's bonus."""
    money = paid_tickets * TICKET_PRICE * (100 - HOUSE_CUT_PERCENT) // 100
    return money + bonus(buyers)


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


def can_use_free(saved: int, used: int, wanted: int) -> int:
    """How many of `wanted` saved free tickets can go into this draw."""
    return max(0, min(wanted, saved, MAX_FREE_PER_DRAW - used))


def can_buy(owned: int, wanted: int) -> int:
    """How many of `wanted` tickets fit under the limit."""
    return max(0, min(wanted, MAX_TICKETS - owned))
