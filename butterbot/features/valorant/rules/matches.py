"""Valorant matches (v1 stored-matches, v2 match): outcomes, totals and match details. No Discord or HTTP code."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from butterbot.features.valorant import rounds
from butterbot.features.valorant.rules.ranks import (
    parse_time,
    period_hours,
    season_key,
    tier_name,
)

# ---------------- Matches ----------------


def ratio(part: float, whole: float) -> float:
    return part / whole if whole else 0.0


def hs_percent(head: int, body: int, leg: int) -> float:
    return ratio(head, head + body + leg) * 100


def kd(kills: int, deaths: int) -> float:
    return kills / deaths if deaths else float(kills)


@dataclass(frozen=True)
class Outcome:
    """A match from one player's side."""

    team_score: int
    enemy_score: int

    @property
    def rounds(self) -> int:
        return self.team_score + self.enemy_score

    @property
    def result(self) -> str:
        if self.team_score > self.enemy_score:
            return "win"
        if self.team_score < self.enemy_score:
            return "loss"
        return "draw"


def outcome(match: dict) -> Outcome:
    """Scores from a v1 stored match: teams {"red": n, "blue": n}, stats.team."""
    teams = {k.lower(): v or 0 for k, v in (match.get("teams") or {}).items()}
    mine = ((match.get("stats") or {}).get("team") or "").lower()
    enemy = "red" if mine == "blue" else "blue"
    return Outcome(teams.get(mine, 0), teams.get(enemy, 0))


def filter_matches(
    matches: list[dict],
    mode: str | None = None,
    season: str | None = None,
    since: datetime | None = None,
) -> list[dict]:
    out = []
    for m in matches:
        meta = m.get("meta") or {}
        if mode and meta.get("mode") != mode:
            continue
        if season and (meta.get("season") or {}).get("short") != season:
            continue
        if since and (
            not meta.get("started_at") or parse_time(meta["started_at"]) < since
        ):
            continue
        out.append(m)
    return out


def latest_season(matches: list[dict]) -> str | None:
    codes = {
        (m.get("meta") or {}).get("season", {}).get("short")
        for m in matches
        if (m.get("meta") or {}).get("season")
    }
    codes.discard(None)
    return max(codes, key=season_key) if codes else None


@dataclass
class Totals:
    matches: int = 0
    wins: int = 0
    losses: int = 0
    draws: int = 0
    kills: int = 0
    deaths: int = 0
    assists: int = 0
    head: int = 0
    body: int = 0
    leg: int = 0
    score: int = 0
    rounds: int = 0
    damage: int = 0
    received: int = 0  # damage taken
    received_known: int = 0  # matches that say how much damage was taken
    # Sides, guns, KAST and clutches (rounds.py), summed over the games that
    # have them: extras_games of them, with extras_rounds rounds.
    extras: dict = field(default_factory=dict)
    extras_games: int = 0
    extras_rounds: int = 0
    # First bloods and deaths, from the games with match details.
    fb: int = 0
    fd: int = 0
    fb_games: int = 0
    # Rounds won after a first blood, over games with both details and extras.
    fb_won: int = 0
    fb_won_of: int = 0
    # Trades, buys and spike sites (rounds.log_stats), over log_games games.
    log: dict = field(default_factory=dict)
    log_games: int = 0
    # Placement (1-10 by ACS in the lobby), from the games with match details.
    place_sum: int = 0
    places: int = 0
    mvp: int = 0  # placed #1
    top3: int = 0
    # Lobby ranks (tier numbers, ranked players only), from match details.
    own_tiers: list[int] = field(default_factory=list)
    team_tiers: list[int] = field(default_factory=list)
    enemy_tiers: list[int] = field(default_factory=list)
    # Solo or with a party: [wins, losses, draws], from games that say.
    solo: list[int] = field(default_factory=lambda: [0, 0, 0])
    party: list[int] = field(default_factory=lambda: [0, 0, 0])
    # Teammates queued with: puuid -> [wins, losses, draws, "name#tag"].
    partners: dict = field(default_factory=dict)
    # Longest runs of wins and losses, in the order the matches are given.
    win_streak: int = 0
    loss_streak: int = 0

    @property
    def win_rate(self) -> float:
        return ratio(self.wins, self.matches) * 100

    @property
    def kd(self) -> float:
        return kd(self.kills, self.deaths)

    @property
    def hs(self) -> float:
        return hs_percent(self.head, self.body, self.leg)

    @property
    def acs(self) -> float:
        return ratio(self.score, self.rounds)

    @property
    def adr(self) -> float:
        return ratio(self.damage, self.rounds)

    @property
    def dd_delta(self) -> float | None:
        """Damage dealt minus taken, per round. None unless every match says
        how much was taken (older saved games don't)."""
        if not self.matches or self.received_known < self.matches:
            return None
        return ratio(self.damage - self.received, self.rounds)

    def per_game(self, value: int) -> float:
        return ratio(value, self.matches)

    @property
    def kast(self) -> float | None:
        """% of rounds with a kill, assist, survival or trade (None: no games
        with round data yet)."""
        if not self.extras_rounds:
            return None
        return ratio(self.extras.get("kast", 0), self.extras_rounds) * 100

    @property
    def fb_conversion(self) -> float | None:
        """% of rounds won after getting the first kill."""
        return ratio(self.fb_won, self.fb_won_of) * 100 if self.fb_won_of else None

    def rate(self, key: str) -> float | None:
        """Win % of an extras [won, played] pair ("atk", "def", "pistol",
        "clutch"); None when there were none."""
        won, played = self.extras.get(key, [0, 0])
        return ratio(won, played) * 100 if played else None

    @property
    def avg_place(self) -> float | None:
        return ratio(self.place_sum, self.places) if self.places else None


def avg_tier(tiers: list[int]) -> str | None:
    """The rank name of the average tier, or None without any."""
    return tier_name(round(sum(tiers) / len(tiers))) if tiers else None


def totals(
    matches: list[dict],
    details: dict[str, "MatchDetail"] | None = None,
    puuid: str | None = None,
) -> Totals:
    """Record, K/D/A, HS%, ACS, damage and round data over v1 stored matches;
    first bloods from `details` (match id -> MatchDetail) for `puuid`."""
    t = Totals()
    run = ("", 0)  # the current streak: result and length
    for m in matches:
        stats = m.get("stats") or {}
        shots = stats.get("shots") or {}
        o = outcome(m)
        t.matches += 1
        t.kills += stats.get("kills", 0)
        t.deaths += stats.get("deaths", 0)
        t.assists += stats.get("assists", 0)
        t.head += shots.get("head", 0)
        t.body += shots.get("body", 0)
        t.leg += shots.get("leg", 0)
        t.score += stats.get("score", 0)
        damage = stats.get("damage") or {}
        t.damage += damage.get("made", 0) or 0
        if damage.get("received") is not None:
            t.received += damage["received"] or 0
            t.received_known += 1
        t.rounds += o.rounds
        index = ("win", "loss", "draw").index(o.result)
        t.wins += index == 0
        t.losses += index == 1
        t.draws += index == 2
        run = (o.result, run[1] + 1 if run[0] == o.result else 1)
        if o.result == "win":
            t.win_streak = max(t.win_streak, run[1])
        elif o.result == "loss":
            t.loss_streak = max(t.loss_streak, run[1])
        detail = (details or {}).get((m.get("meta") or {}).get("id"))
        if detail and puuid:
            t.fb += detail.first_bloods.get(puuid, 0)
            t.fd += detail.first_deaths.get(puuid, 0)
            t.fb_games += 1
            _add_lobby(t, detail, puuid, index)
        if stats.get("log"):
            rounds.merge(t.log, stats["log"])
            t.log_games += 1
        if stats.get("extras"):
            rounds.merge(t.extras, stats["extras"])
            t.extras_games += 1
            t.extras_rounds += o.rounds
            if detail and puuid:
                t.fb_won += stats["extras"].get("fb_won", 0)
                t.fb_won_of += detail.first_bloods.get(puuid, 0)
    return t


def _add_lobby(t: Totals, detail: "MatchDetail", puuid: str, index: int) -> None:
    """Placement, lobby ranks and party from one game's details; `index` is
    0, 1 or 2 for a win, loss or draw."""
    if place := detail.placement(puuid):
        t.place_sum += place
        t.places += 1
        t.mvp += place == 1
        t.top3 += place <= 3
    team = detail.teams.get(puuid)
    if team is None:
        return
    for other, tier in detail.tiers.items():
        if tier is None or tier < 3:  # unrated
            continue
        if other == puuid:
            t.own_tiers.append(tier)
        else:
            (t.team_tiers if detail.teams.get(other) == team else t.enemy_tiers).append(
                tier
            )
    party = detail.parties.get(puuid)
    if party is None:
        return
    mates = [
        other
        for other, p in detail.parties.items()
        if p == party and other != puuid and detail.teams.get(other) == team
    ]
    (t.party if mates else t.solo)[index] += 1
    for mate in mates:
        row = t.partners.setdefault(mate, [0, 0, 0, detail.names.get(mate, "?")])
        row[index] += 1


def map_of(match: dict) -> str:
    return ((match.get("meta") or {}).get("map") or {}).get("name") or "Unknown"


def agent_of(match: dict) -> str:
    return ((match.get("stats") or {}).get("character") or {}).get("name") or "Unknown"


def group(matches: list[dict], key) -> dict[str, list[dict]]:
    """Matches by key(match) (map_of, agent_of), most played first."""
    out: dict[str, list[dict]] = defaultdict(list)
    for m in matches:
        out[key(m)].append(m)
    return dict(sorted(out.items(), key=lambda kv: (-len(kv[1]), kv[0])))


def recent_form(matches: list[dict], n: int = 10) -> list[str]:
    """'win', 'loss' or 'draw' for the newest `n` matches, newest first."""
    return [outcome(m).result for m in matches[:n]]


def select_period(
    matches: list[dict], period: str, now: datetime
) -> tuple[list[dict], str | None]:
    """(Competitive matches in the period, the act code when period is "act")."""
    competitive = filter_matches(matches, mode="Competitive")
    if period == "act":
        season = latest_season(competitive)
        return filter_matches(competitive, season=season), season
    hours = period_hours(period)
    if hours is None:
        return competitive, None
    return filter_matches(competitive, since=now - timedelta(hours=hours)), None


# ---------------- Match details (v2 /match) ----------------


def match_players(details: dict) -> list[dict]:
    players = ((details or {}).get("data") or {}).get("players") or []
    if isinstance(players, dict):
        players = players.get("all_players") or []
    return players


def match_scores(details: dict) -> tuple[int, int]:
    """(red rounds won, blue rounds won)."""
    teams = ((details or {}).get("data") or {}).get("teams") or {}
    red = (teams.get("red") or {}).get("rounds_won", 0) or 0
    blue = (teams.get("blue") or {}).get("rounds_won", 0) or 0
    return red, blue


@dataclass(frozen=True)
class MatchDetail:
    acs: dict[str, int]  # puuid -> ACS
    first_bloods: dict[str, int]
    first_deaths: dict[str, int]
    # Everyone in the game, by puuid (empty for details saved without them).
    teams: dict[str, str] = field(default_factory=dict)  # "red" or "blue"
    tiers: dict[str, int | None] = field(default_factory=dict)
    parties: dict[str, str | None] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)  # "name#tag"
    # Combat scores (empty for details saved without them: ACS then ranks)
    scores: dict[str, int] = field(default_factory=dict)

    def placement(self, puuid: str) -> int | None:
        """1-10 by combat score across both teams, as the scoreboard sorts.
        Equal scores share a place (two at the top are both #1, the next is
        #3), like the leaderboard's Match MVP (rounds.placings)."""
        by = self.scores or self.acs
        if puuid not in by:
            return None
        return 1 + sum(score > by[puuid] for score in by.values())


def match_detail(details: dict) -> MatchDetail:
    """ACS per player and first bloods/deaths per player from a v2 match."""
    rounds_played = sum(match_scores(details)) or 1
    acs = {
        p["puuid"]: round(((p.get("stats") or {}).get("score", 0)) / rounds_played)
        for p in match_players(details)
        if p.get("puuid")
    }
    players = [p for p in match_players(details) if p.get("puuid")]
    fb, fd = defaultdict(int), defaultdict(int)
    for rnd in ((details or {}).get("data") or {}).get("rounds") or []:
        kills = [
            k
            for ps in rnd.get("player_stats") or []
            for k in ps.get("kill_events") or []
        ]
        if not kills:
            continue
        first = min(kills, key=lambda k: k.get("kill_time_in_round", float("inf")))
        if first.get("killer_puuid"):
            fb[first["killer_puuid"]] += 1
        if first.get("victim_puuid"):
            fd[first["victim_puuid"]] += 1
    return MatchDetail(
        acs,
        dict(fb),
        dict(fd),
        {p["puuid"]: (p.get("team") or "").lower() for p in players},
        {p["puuid"]: p.get("currenttier") for p in players},
        {p["puuid"]: p.get("party_id") for p in players},
        {p["puuid"]: f"{p.get('name', '?')}#{p.get('tag', '')}" for p in players},
        {p["puuid"]: (p.get("stats") or {}).get("score", 0) or 0 for p in players},
    )
