"""/valorant matchup: the real records behind a lineup (each player on the map
and agent, their best picks there, how they do together), from saved games.

Matchmaking makes Competitive games about 50/50: on the saved games nothing
known before a game (rank, map, agent, recent form, party, even a trained
model) called the winner better than ~52%. So the screen leads with the
records, and its "records estimate" is a rough number from them, shown with
how often it called past games right."""

import sys
from collections import defaultdict
from dataclasses import dataclass, field

FEW = 5  # fewer games than this: shown, but marked as few
RECENT = 20  # "lately": a player's newest games
MAX_TEAM = 5
# The estimate counts each record as if it had this many extra games at 50%.
# Chosen on 11,473 saved team games (older 80%, only earlier games for each,
# tested on the newest 20%): at 10 the estimate read 41-58% and did worse than
# saying 50% (log loss 0.696 vs 0.693); at 160 it reads about 48.5-51.5%,
# just better than 50% (0.6929), and calls the same share right (2026-12-26).
SHRINK = 160
ESTIMATE_RANGE = (25, 75)  # the estimate never says more than this
# How often `estimate` called the winner on those newest games.
ESTIMATE_RIGHT = 51


@dataclass(frozen=True, slots=True)
class Played:
    """One saved game from one tracked player's side."""

    started: str
    map: str
    agent: str
    won: bool | None  # None: a draw
    mates: tuple[str, ...]  # the tracked players on their team (puuids)


@dataclass(frozen=True)
class Record:
    wins: int = 0
    losses: int = 0
    draws: int = 0

    @property
    def games(self) -> int:
        return self.wins + self.losses + self.draws

    @property
    def rate(self) -> float:
        """Wins out of decided games (0.5 with none)."""
        decided = self.wins + self.losses
        return self.wins / decided if decided else 0.5

    @property
    def few(self) -> bool:
        return self.games < FEW

    @property
    def shrunk(self) -> float:
        """The win rate pulled toward 50% by SHRINK games, as the estimate
        counts it: Competitive games are matched close to 50/50."""
        return (self.wins + SHRINK / 2) / (self.wins + self.losses + SHRINK)


def record_of(games) -> Record:
    wins = losses = draws = 0
    for g in games:
        if g.won is None:
            draws += 1
        elif g.won:
            wins += 1
        else:
            losses += 1
    return Record(wins, losses, draws)


def played_in(game: dict, tracked: dict[str, str]) -> list[tuple[str, Played]]:
    """A saved game (compact_game's shape) from each tracked player's side.
    `tracked` maps each tracked puuid to itself, so every entry shares one
    string per player instead of a copy per game (thousands of games)."""
    if game.get("mode", "Competitive") != "Competitive":
        return []
    score = game.get("rounds") or {}
    teams: dict[str, list[str]] = defaultdict(list)
    for p in game.get("players") or []:
        if (puuid := tracked.get(p.get("puuid"))) is not None:
            teams[(p.get("team") or "").lower()].append(puuid)
    if not teams:
        return []
    started = game.get("started_at") or ""
    map_name = sys.intern(game.get("map") or "Unknown")
    out = []
    for p in game["players"]:
        puuid = tracked.get(p.get("puuid"))
        if puuid is None:
            continue
        team = (p.get("team") or "").lower()
        mine = score.get(team, 0)
        theirs = sum(v for k, v in score.items() if k != team)
        won = None if mine == theirs else mine > theirs
        mates = tuple(m for m in teams[team] if m != puuid)
        agent = sys.intern(p.get("agent") or "Unknown")
        out.append((puuid, Played(started, map_name, agent, won, mates)))
    return out


def by_player(games: list[list[tuple[str, Played]]]) -> dict[str, list[Played]]:
    """Every tracked player's games, newest first."""
    found: dict[str, list[Played]] = defaultdict(list)
    for entries in games:
        for puuid, played in entries:
            found[puuid].append(played)
    for played in found.values():
        played.sort(key=lambda g: g.started, reverse=True)
    return dict(found)


def most_common(values, limit: int = 25) -> list[str]:
    """Values most common first (ties by name), at most `limit`."""
    counts: dict[str, int] = defaultdict(int)
    for v in values:
        counts[v] += 1
    return sorted(counts, key=lambda v: (-counts[v], v))[:limit]


@dataclass(frozen=True)
class PlayerLines:
    puuid: str
    overall: Record
    recent: Record
    agent: str | None = None
    on_map: Record | None = None  # with a map picked
    on_agent: Record | None = None  # with an agent picked
    agent_on_map: Record | None = None  # with both
    best_here: tuple[str, Record] | None = None  # their best agent on the map


@dataclass(frozen=True)
class Report:
    map: str | None
    players: list[PlayerLines]
    together: list[tuple[str, Record]] = field(default_factory=list)  # (mate, record)
    all_together: Record | None = None  # 3+ players: games with all of them
    best_map: tuple[str, Record] | None = None
    worst_map: tuple[str, Record] | None = None
    games_read: int = 0  # the first player's saved games
    estimate: int | None = None  # the records estimate, a percent


def _best_agent(games: list[Played]) -> tuple[str, Record] | None:
    """The agent with the best record in these games (FEW+ games)."""
    by_agent: dict[str, list[Played]] = defaultdict(list)
    for g in games:
        by_agent[g.agent].append(g)
    records = [(a, record_of(gs)) for a, gs in by_agent.items()]
    records = [(a, r) for a, r in records if not r.few]
    if not records:
        return None
    return max(records, key=lambda ar: (ar[1].rate, ar[1].games, ar[0]))


def _map_ends(games: list[Played]) -> tuple[tuple | None, tuple | None]:
    """The best and worst maps in these games (FEW+ games each)."""
    by_map: dict[str, list[Played]] = defaultdict(list)
    for g in games:
        by_map[g.map].append(g)
    records = [(m, record_of(gs)) for m, gs in by_map.items()]
    records = [(m, r) for m, r in records if not r.few]
    if len(records) < 2:
        return None, None
    best = max(records, key=lambda mr: (mr[1].rate, mr[1].games))
    worst = min(records, key=lambda mr: (mr[1].rate, -mr[1].games))
    return best, worst


AGENT_ON_MAP, MAP_AND_AGENT, MAP, AGENT, OVERALL = (
    "agent on map",
    "map and agent",
    "map",
    "agent",
    "overall",
)


def rate_of(p: PlayerLines) -> tuple[float, str] | None:
    """The rate the estimate uses for one player and which record it came
    from: this agent on this map, else the map and agent records, else
    overall (each with FEW+ games)."""
    if p.agent_on_map is not None and not p.agent_on_map.few:
        return p.agent_on_map.shrunk, AGENT_ON_MAP
    on_map = p.on_map is not None and not p.on_map.few
    on_agent = p.on_agent is not None and not p.on_agent.few
    if on_map and on_agent:
        return (p.on_map.shrunk + p.on_agent.shrunk) / 2, MAP_AND_AGENT
    if on_map:
        return p.on_map.shrunk, MAP
    if on_agent:
        return p.on_agent.shrunk, AGENT
    return (p.overall.shrunk, OVERALL) if p.overall.games else None


def player_rate(p: PlayerLines) -> float | None:
    """Just the rate from rate_of."""
    found = rate_of(p)
    return found[0] if found else None


def estimate(players: list[PlayerLines]) -> int | None:
    """The records estimate: the team's records (player_rate) averaged, as a
    percent within ESTIMATE_RANGE; None when nobody has saved games."""
    rates = [r for p in players if (r := player_rate(p)) is not None]
    if not rates:
        return None
    low, high = ESTIMATE_RANGE
    return min(max(round(100 * sum(rates) / len(rates)), low), high)


def report(
    team: list[str],
    played: dict[str, list[Played]],
    map_name: str | None = None,
    agents: dict[str, str] | None = None,
) -> Report:
    """The lineup's records: `team` is puuids; Together counts the first
    player's games."""
    agents = agents or {}
    lines = []
    for puuid in team:
        games = played.get(puuid, [])
        agent = agents.get(puuid)
        on_map = [g for g in games if g.map == map_name] if map_name else None
        on_agent = [g for g in games if g.agent == agent] if agent else None
        both = (
            [g for g in on_map if g.agent == agent]
            if on_map is not None and agent
            else None
        )
        lines.append(
            PlayerLines(
                puuid=puuid,
                overall=record_of(games),
                recent=record_of(games[:RECENT]),
                agent=agent,
                on_map=record_of(on_map) if on_map is not None else None,
                on_agent=record_of(on_agent) if on_agent is not None else None,
                agent_on_map=record_of(both) if both is not None else None,
                # a better pick here: only when the map and an agent are picked
                best_here=_best_agent(on_map) if on_map and agent else None,
            )
        )
    first = played.get(team[0], []) if team else []
    mates = team[1:]
    together = [(m, record_of(g for g in first if m in g.mates)) for m in mates]
    with_all = [g for g in first if all(m in g.mates for m in mates)]
    # best and worst maps only when a map is picked, to compare it with
    best, worst = _map_ends(with_all) if map_name else (None, None)
    return Report(
        map=map_name,
        players=lines,
        together=together,
        all_together=record_of(with_all) if len(mates) >= 2 else None,
        best_map=best,
        worst_map=worst,
        games_read=len(first),
        estimate=estimate(lines),
    )
