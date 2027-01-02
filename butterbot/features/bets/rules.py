"""Pool bets (decision 0017). No Discord or database code.

Anyone opens a bet: their own question with 2-5 answers (Yes / No unless
they write others). For a few minutes people stake on an
answer; then whoever opened it (or a mod) posts the right one, and the bet
pays out as a pool: the other answers' money is shared by the winners, in
proportion to their stakes, so the bot never makes or keeps money.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

WINDOW = 2  # minutes a bet takes stakes, unless its opener picks another
WINDOW_MIN, WINDOW_MAX = 2, 60
# No result from a mod this long after betting closed: every stake goes back,
# so money can't stay stuck in a forgotten bet.
GIVE_BACK_AFTER = timedelta(hours=6)
CHECK_EVERY = 2  # minutes between the job's looks at waiting bets
# Until the bet ends (betting open, then waiting for its result) the card
# stays near the bottom of the chat: once this many messages are under it,
# it's sent again (at most once per STICKY_GAP
# seconds, so a busy chat doesn't churn it).
STICKY_AFTER = 5
STICKY_GAP = 30
OPEN_LIMIT = 10  # bets waiting in one server at a time
PER_PERSON = 2  # bets one person has waiting at a time
MIN_ANSWERS, MAX_ANSWERS = 2, 5  # five fit in one row of buttons
QUESTION_LEN, ANSWER_LEN = 200, 60

DEFAULT_ANSWERS = "Yes\nNo"  # the form starts with these
# Answers whose button is green or red; any other is blue.
GOOD = {"yes", "win", "over", "true"}
BAD = {"no", "lose", "under", "false"}


class BadForm(ValueError):
    """A form that can't open a bet; the message says what to fix."""


def _minutes_text(text: str) -> str:
    """'10', '10m', '10 min', '10 mins', '10 minutes' -> '10'."""
    text = text.strip().lower()
    for unit in ("minutes", "minute", "mins", "min", "m"):
        if text.endswith(unit):
            return text.removesuffix(unit).strip()
    return text


def parse_minutes(text: str) -> int:
    """The form's minutes; empty: WINDOW."""
    text = _minutes_text(text)
    if not text:
        return WINDOW
    if not text.isdigit() or not WINDOW_MIN <= int(text) <= WINDOW_MAX:
        raise BadForm(
            f"Betting stays open {WINDOW_MIN} to {WINDOW_MAX} minutes: "
            f"write a number like {WINDOW}."
        )
    return int(text)


EXTEND_BY = 1  # Add time's minutes when left empty
# Add time keeps betting open at most WINDOW_MAX minutes from now, and at most
# OPEN_AT_MOST after the bet opened, so a bet can't be kept open for good.
OPEN_AT_MOST = timedelta(hours=3)


def parse_extra(text: str, left: float, since_open: float = 0) -> int:
    """Add time's minutes (empty: EXTEND_BY); `left`: minutes betting has
    left now; `since_open`: minutes since the bet opened."""
    text = _minutes_text(text)
    total = OPEN_AT_MOST.total_seconds() / 60
    most = max(int(min(WINDOW_MAX - left, total - since_open - left)), 0)
    if most < 1:
        raise BadForm(
            f"Betting can't stay open longer: {WINDOW_MAX} minutes from now and "
            f"{int(total // 60)} hours in all are the most."
        )
    if not text:
        return min(EXTEND_BY, most)
    if not text.isdigit() or not 1 <= int(text) <= most:
        raise BadForm(f"Add 1 to {most} minutes.")
    return int(text)


def parse_answers(text: str) -> dict[str, str]:
    """The form's answers, one per line, as {key: answer}: keys are "0",
    "1", ... (stakes keep the key). Empty and repeated lines are skipped."""
    answers: list[str] = []
    for line in text.splitlines():
        answer = " ".join(line.split())
        if answer and answer.lower() not in (a.lower() for a in answers):
            answers.append(answer)
    if not MIN_ANSWERS <= len(answers) <= MAX_ANSWERS:
        raise BadForm(
            f"Write {MIN_ANSWERS} to {MAX_ANSWERS} different answers, one per line."
        )
    if long := next((a for a in answers if len(a) > ANSWER_LEN), None):
        raise BadForm(
            f"Keep each answer to {ANSWER_LEN} characters: `{long[:20]}...` is longer."
        )
    return {str(i): answer for i, answer in enumerate(answers)}


class Status:
    OPEN = "open"  # taking stakes, or waiting for its result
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
    """Share the pot among the stakes on `winner`; with no winner (it was
    given back), or no one on the winner or the other answers, every stake
    goes back."""
    if not stakes:
        return Result(winner, {}, {}, "No one bet")
    if winner is None:
        return Result(None, {}, _by_user(stakes))
    won = [s for s in stakes if s.side == winner]
    lost = [s for s in stakes if s.side != winner]
    if not won or not lost:
        why = "No one bet on that answer" if not won else "No one bet against it"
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


def wins(totals: dict[str, tuple[int, int]]) -> dict[str, float | None]:
    """side: what each coin on it wins if it wins, on top of coming back (the
    other answers' money over the money on it: 2.0 wins $2 a $1), rounded down
    to a tenth so the card never promises more; None for a side no one is on
    yet, 0 for one no one has bet against."""
    pot = sum(money for money, _ in totals.values())
    return {
        side: math.floor((pot - money) / money * 10) / 10 if money else None
        for side, (money, _) in totals.items()
    }


def bettors(stakes: list[Stake], side: str) -> list[tuple[int, int]]:
    """(user_id, money they have on `side`), most first; ties in the order
    they first bet."""
    on: dict[int, int] = {}
    for s in stakes:
        if s.side == side:
            on[s.user_id] = on.get(s.user_id, 0) + s.amount
    return sorted(on.items(), key=lambda pair: -pair[1])


def totals(stakes: list[Stake], sides: dict[str, str]) -> dict[str, tuple[int, int]]:
    """side: (money on it, people on it), in the bet's order."""
    out = {}
    for side in sides:
        on = [s for s in stakes if s.side == side]
        out[side] = (sum(s.amount for s in on), len({s.user_id for s in on}))
    return out
