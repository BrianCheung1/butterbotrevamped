"""Bets on a Valorant player's next Competitive game (decision 0017). No
Discord or database code.

A mod opens a bet on a saved player; for a few minutes anyone bets on a side.
The first Competitive game of theirs that started after the bet opened (or
just before: a mod opens it in agent select) settles it, as a pool: the
losing side's money is shared by the winners, in proportion to their stakes,
so the bot never makes or keeps money. Stakes placed after the game started
are given back, since by then the score could be seen.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

WINDOW = 5  # minutes a bet takes stakes, unless the mod picks another
WINDOW_MIN, WINDOW_MAX = 2, 10
# A game that started this long before the bet opened still counts: a mod
# opens it in agent select, and Riot's start time can be a little earlier.
EARLY_START = timedelta(minutes=5)
WAIT_LIMIT = timedelta(hours=3)  # no game this long after closing: all given back
CHECK_EVERY = 2  # minutes between looks at the players' match lists
OPEN_LIMIT = 5  # open bets in one server at a time
REMAKE_ROUNDS = 5  # fewer rounds than this: a remake, not a result

WIN, LOSE = "win", "lose"
SIDES = {WIN: "Win", LOSE: "Lose"}
GOOD_SIDE = WIN  # the only side the player themselves may take


class Status:
    OPEN = "open"  # taking stakes, or waiting for the game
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


def counts(game_start: datetime, opened_at: datetime) -> bool:
    """Whether a game that started then can settle a bet opened then."""
    return game_start >= opened_at - EARLY_START


def outcome(game: dict, puuid: str) -> tuple[str | None, str | None]:
    """(side that won, None) from a saved game (valorant compact_game), or
    (None, why) when it can't settle a bet: a remake or a draw."""
    me = next((p for p in game.get("players") or [] if p["puuid"] == puuid), None)
    if me is None:
        return None, "They weren't in the game"
    rounds = {team.lower(): won for team, won in (game.get("rounds") or {}).items()}
    mine = rounds.get((me.get("team") or "").lower(), 0)
    theirs = sum(rounds.values()) - mine
    if mine + theirs < REMAKE_ROUNDS:
        return None, "The game was remade"
    if mine == theirs:
        return None, "The game was a draw"
    return (WIN if mine > theirs else LOSE), None


def score(game: dict, puuid: str) -> str:
    """ "13-8 on Ascent", their team's rounds first."""
    me = next((p for p in game.get("players") or [] if p["puuid"] == puuid), {})
    rounds = {team.lower(): won for team, won in (game.get("rounds") or {}).items()}
    mine = rounds.get((me.get("team") or "").lower(), 0)
    return f"{mine}-{sum(rounds.values()) - mine} on {game.get('map') or 'Unknown'}"


def pool(stakes: list[Stake], winner: str | None, started: datetime | None) -> Result:
    """Share the pot. Stakes placed after `started` go back first; when no
    one is left on one of the sides, every stake goes back."""
    late = [s for s in stakes if started is not None and s.placed_at > started]
    kept = [s for s in stakes if s not in late]
    refunds = _by_user(late)
    if winner is None:
        return Result(None, {}, _merge(refunds, _by_user(kept)))
    won = [s for s in kept if s.side == winner]
    lost = [s for s in kept if s.side != winner]
    if not won or not lost:
        why = "No one was on the other side" if kept else None
        return Result(winner, {}, _merge(refunds, _by_user(kept)), why)
    stakes_won, pot = _by_user(won), sum(s.amount for s in kept)
    total = sum(stakes_won.values())
    payouts = {user: amount * pot // total for user, amount in stakes_won.items()}
    # Rounding down leaves a few coins: one each to the biggest stakes, so
    # all of the pot is paid out.
    left = pot - sum(payouts.values())
    for user in sorted(stakes_won, key=lambda u: (-stakes_won[u], u))[:left]:
        payouts[user] += 1
    return Result(winner, payouts, refunds)


def _by_user(stakes: list[Stake]) -> dict[int, int]:
    out: dict[int, int] = {}
    for s in stakes:
        out[s.user_id] = out.get(s.user_id, 0) + s.amount
    return out


def _merge(a: dict[int, int], b: dict[int, int]) -> dict[int, int]:
    out = dict(a)
    for user, amount in b.items():
        out[user] = out.get(user, 0) + amount
    return out


def totals(stakes: list[Stake]) -> dict[str, tuple[int, int]]:
    """side: (money on it, people on it)."""
    out = {}
    for side in SIDES:
        on = [s for s in stakes if s.side == side]
        out[side] = (sum(s.amount for s in on), len({s.user_id for s in on}))
    return out
