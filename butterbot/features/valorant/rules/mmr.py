"""Valorant MMR history (v2/v3 mmr-history): placements, results and the RR summary. No Discord or HTTP code."""

import itertools
from dataclasses import dataclass
from datetime import datetime

from butterbot.features.valorant.rules.ranks import elo_tier, parse_time, tier_name

# ---------------- MMR history ----------------


def merge_history(recent: dict | None, stored: dict | None) -> list[dict]:
    """v2 mmr-history + v2 stored-mmr-history, one entry per match, newest first."""
    recent_rows = ((recent or {}).get("data") or {}).get("history") or []
    stored_rows = (stored or {}).get("data") or []
    seen, merged = set(), []
    for row in [*recent_rows, *stored_rows]:
        match_id = row.get("match_id")
        if match_id and match_id not in seen and row.get("date"):
            seen.add(match_id)
            merged.append(row)
    merged.sort(key=lambda r: parse_time(r["date"]), reverse=True)
    return merged


def is_placement(row: dict) -> bool:
    """A placement game in the RR history: tier 0 (Unrated), 0 RR and no
    change, whatever its result; or the game that ended them (marked by
    `mark_placements`), which shows the rank it gave with no change."""
    return (row.get("tier") or {}).get("id") == 0 or bool(row.get("placed"))


def _act(row: dict) -> str | None:
    season = row.get("season")
    return season.get("short") if isinstance(season, dict) else season


def mark_placements(history: list[dict]) -> list[dict]:
    """History newest first, with each game that set a new rank marked
    "placed" (a copy): the first ranked game after placement games (Unrated)
    or of a new act. Its rank doesn't follow from the game before, so RR
    starts from it, and its RR change isn't a win or loss."""
    out = []
    for i, row in enumerate(history):
        older = history[i + 1] if i + 1 < len(history) else None
        if (
            not is_placement(row)
            and older is not None
            and (
                (older.get("tier") or {}).get("id") == 0
                or (_act(row) and _act(older) and _act(row) != _act(older))
            )
        ):
            row = {**row, "placed": True}
        out.append(row)
    return out


def history_result(row: dict) -> str | None:
    """'win', 'loss' or 'draw' for an RR history row: from the RR change, or
    for a placement game from its saved game ("result", set by the service);
    None when a placement game's result isn't known."""
    if is_placement(row):
        if "result" in row or not row.get("placed"):
            return row.get("result")
        # Its saved game isn't known: an RR change still says which way it went.
        change = row.get("last_change", 0) or 0
        return "win" if change > 0 else "loss" if change < 0 else None
    change = row.get("last_change", 0) or 0
    return "win" if change > 0 else "loss" if change < 0 else "draw"


@dataclass(frozen=True)
class MMRSummary:
    matches: list[dict]  # every game, placement games too
    wins: int
    losses: int
    draws: int
    start_elo: int  # RR movement counts ranked games only
    start_rank: str
    rr_change: int
    first_at: datetime
    last_at: datetime
    placements: int = 0  # placement games among the matches

    @property
    def rated(self) -> list[dict]:
        """The ranked games since the rank was last set (by placements):
        the ones that move RR from `start_elo`."""
        return list(itertools.takewhile(lambda m: not is_placement(m), self.matches))

    @property
    def win_rate(self) -> float:
        """Of the games with a known result."""
        decided = self.wins + self.losses + self.draws
        return self.wins / decided if decided else 0.0

    def _average(self, won: bool) -> float | None:
        changes = [m.get("last_change", 0) for m in self.rated]
        picked = [c for c in changes if (c > 0 if won else c < 0)]
        return sum(picked) / len(picked) if picked else None

    @property
    def avg_gain(self) -> float | None:
        """Average RR a win gave, or None without wins."""
        return self._average(won=True)

    @property
    def avg_loss(self) -> float | None:
        """Average RR a loss took (negative), or None without losses."""
        return self._average(won=False)


def rank_name(row: dict) -> str:
    """The rank an RR history row shows."""
    return (row.get("tier") or {}).get("name") or tier_name(elo_tier(row["elo"]))


def summarize_mmr(history: list[dict], since: datetime) -> MMRSummary | None:
    """RR movement inside the window, or None if no matches were played in it.
    Placement games count in the record (when their result is known) but not
    in the RR movement: they have no RR."""
    history = mark_placements(history)
    inside = [m for m in history if parse_time(m["date"]) >= since]
    if not inside:
        return None
    # RR moves from the newest placement on: the game that ended them gave
    # the rank to start from. Older games (last act's) are a different rank.
    rated = list(itertools.takewhile(lambda m: not is_placement(m), inside))
    older = inside[len(rated)] if len(rated) < len(inside) else None
    if older is None:  # no placements in the period: the game just before it
        older = next((m for m in history if parse_time(m["date"]) < since), None)
    if older is not None and (older.get("placed") or not is_placement(older)):
        start_elo = older["elo"]
        start_rank = rank_name(older)
    elif rated:  # nothing known before: start from before the first change
        first = rated[-1]
        start_elo = first["elo"] - (first.get("last_change", 0) or 0)
        start_rank = tier_name(elo_tier(start_elo))
    else:  # only placement games so far: no rank yet
        start_elo, start_rank = 0, "Unrated"
    results = [history_result(m) for m in inside]
    return MMRSummary(
        matches=inside,
        wins=results.count("win"),
        losses=results.count("loss"),
        draws=results.count("draw"),
        start_elo=start_elo,
        start_rank=start_rank,
        rr_change=rated[0]["elo"] - start_elo if rated else 0,
        placements=sum(is_placement(m) for m in inside),
        first_at=parse_time(inside[-1]["date"]),
        last_at=parse_time(inside[0]["date"]),
    )
