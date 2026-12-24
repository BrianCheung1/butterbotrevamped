"""Places on a leaderboard, where players with the same score share one."""

from collections.abc import Callable, Hashable


def placed(rows: list[dict], score: Callable[[dict], Hashable]) -> list[dict]:
    """`rows` (already in board order) with "place" set on each: equal scores
    share a place and the next score takes the next number (1, 1, 2)."""
    place, last = 0, object()
    for row in rows:
        if (now := score(row)) != last:
            place, last = place + 1, now
        row["place"] = place
    return rows
