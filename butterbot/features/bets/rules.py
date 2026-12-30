"""Bets on a Valorant player's next game (decision 0017). No Discord or
database code.

A mod opens a bet on a saved player; for a few minutes anyone bets on a side.
After the game a mod posts the result, and the bet pays out as a pool: the
losing side's money is shared by the winners, in proportion to their stakes,
so the bot never makes or keeps money.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

WINDOW = 5  # minutes a bet takes stakes, unless the mod picks another
WINDOW_MIN, WINDOW_MAX = 2, 10
# No result from a mod this long after betting closed: every stake goes back,
# so money can't stay stuck in a forgotten bet.
GIVE_BACK_AFTER = timedelta(hours=6)
CHECK_EVERY = 2  # minutes between the job's looks at waiting bets
OPEN_LIMIT = 5  # open bets in one server at a time

WIN, LOSE = "win", "lose"
SIDES = {WIN: "Win", LOSE: "Lose"}
GOOD_SIDE = WIN  # the only side the player themselves may take


class Status:
    OPEN = "open"  # taking stakes, or waiting for a mod's result
    SETTLED = "settled"
    REFUNDED = "refunded"


@dataclass(frozen=True)
class Stake:
    user_id: int
    side: str
    amount: int
    placed_at: datetime


@dataclass(frozen=True)
class Result:
    """How a bet ended: `winner` is the side that won, or None when every
    stake goes back (`why` says why)."""

    winner: str | None
    payouts: dict[int, int]  # user: money back, their stake included
    refunds: dict[int, int]  # user: stake given back
    why: str | None = None


def window(minutes: int | None) -> int:
    return min(max(minutes or WINDOW, WINDOW_MIN), WINDOW_MAX)


def pool(stakes: list[Stake], winner: str | None) -> Result:
    """Share the pot among the stakes on `winner`; with no winner (a mod
    gave it back), or no one on one of the sides, every stake goes back."""
    if winner is None:
        return Result(None, {}, _by_user(stakes))
    won = [s for s in stakes if s.side == winner]
    lost = [s for s in stakes if s.side != winner]
    if not won or not lost:
        why = "No one was on the other side" if stakes else None
        return Result(winner, {}, _by_user(stakes), why)
    stakes_won, pot = _by_user(won), sum(s.amount for s in stakes)
    total = sum(stakes_won.values())
    payouts = {user: amount * pot // total for user, amount in stakes_won.items()}
    # Rounding down leaves a few coins: one each to the biggest stakes, so
    # all of the pot is paid out.
    left = pot - sum(payouts.values())
    for user in sorted(stakes_won, key=lambda u: (-stakes_won[u], u))[:left]:
        payouts[user] += 1
    return Result(winner, payouts, {})


def _by_user(stakes: list[Stake]) -> dict[int, int]:
    out: dict[int, int] = {}
    for s in stakes:
        out[s.user_id] = out.get(s.user_id, 0) + s.amount
    return out


def totals(stakes: list[Stake]) -> dict[str, tuple[int, int]]:
    """side: (money on it, people on it)."""
    out = {}
    for side in SIDES:
        on = [s for s in stakes if s.side == side]
        out[side] = (sum(s.amount for s in on), len({s.user_id for s in on}))
    return out
