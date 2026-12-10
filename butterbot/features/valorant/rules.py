"""Valorant numbers and parsing, with no Discord or HTTP code.

Inputs are the HenrikDev API payloads (v1 stored-matches, v2 match, v2/v3 mmr)."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

DEFAULT_REGION = "na"

# /valorant stats periods: key -> (label, hours back or None). "act" is the
# latest act in the player's matches; "all" is every stored Competitive match.
PERIODS = {
    "day": ("Last 24 hours", 24),
    "week": ("Last 7 days", 24 * 7),
    "month": ("Last 30 days", 24 * 30),
    "act": ("This act", None),
    "all": ("All stored matches", None),
}
DEFAULT_PERIOD = "act"
# /valorant mmr periods: MMR history only reaches back so far.
MMR_PERIODS = {k: PERIODS[k] for k in ("day", "week", "month")}
DEFAULT_MMR_PERIOD = "day"


def period_hours(period: str) -> int | None:
    return PERIODS[period][1]


def period_label(period: str) -> str:
    return PERIODS[period][0]


# Rank icons by competitive tier number (valorant-api.com's public CDN).
TIER_ICON = (
    "https://media.valorant-api.com/competitivetiers/"
    "03621f52-342b-cf4e-4f86-9350a49c6d04/{tier}/smallicon.png"
)


def rank_icon(tier: int | None) -> str | None:
    return TIER_ICON.format(tier=tier) if tier else None


def tracker_link(name: str, tag: str) -> str:
    from urllib.parse import quote

    return (
        "https://tracker.gg/valorant/profile/riot/"
        f"{quote(f'{name}#{tag}', safe='')}/overview"
    )


RANK_ORDER = {
    "radiant": 28,
    "immortal 3": 27, "immortal 2": 26, "immortal 1": 25,
    "ascendant 3": 24, "ascendant 2": 23, "ascendant 1": 22,
    "diamond 3": 21, "diamond 2": 20, "diamond 1": 19,
    "platinum 3": 18, "platinum 2": 17, "platinum 1": 16,
    "gold 3": 15, "gold 2": 14, "gold 1": 13,
    "silver 3": 12, "silver 2": 11, "silver 1": 10,
    "bronze 3": 9, "bronze 2": 8, "bronze 1": 7,
    "iron 3": 6, "iron 2": 5, "iron 1": 4,
    "unrated": 0,
}  # fmt: skip

ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8,
         "IX": 9, "X": 10}  # fmt: skip


# ---------------- Basics ----------------


def parse_time(value: str) -> datetime:
    """An API timestamp ('2026-01-01T12:00:00.000Z') as an aware UTC datetime."""
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def rank_value(rank: str) -> int:
    return RANK_ORDER.get((rank or "").lower(), -1)


def season_key(code: str) -> tuple[int, int]:
    """'e8a3' or 'e9aII' -> (episode, act), for picking the latest. (0, 0) if odd."""
    code = (code or "").lower()
    if not code.startswith("e") or "a" not in code[1:]:
        return (0, 0)
    episode, _, act = code[1:].partition("a")
    try:
        ep = int(episode)
    except ValueError:
        return (0, 0)
    act_num = int(act) if act.isdigit() else ROMAN.get(act.upper(), 0)
    return (ep, act_num)


@dataclass(frozen=True)
class Rank:
    name: str
    rr: int
    games_needed: int = 0
    shields: int = 0
    tier: int | None = None  # competitive tier number, for the rank icon


def parse_rank(mmr: dict) -> Rank:
    """The current rank from a v3 mmr payload ({"data": {"current": ...}})."""
    current = ((mmr or {}).get("data") or {}).get("current") or {}
    if not current:
        raise ValueError("MMR data has no current rank")
    games_needed = current.get("games_needed_for_rating", 0) or 0
    shields = current.get("rank_protection_shields", 0) or 0
    if games_needed > 0:
        return Rank("Unrated", 0, games_needed, shields)
    tier = current.get("tier") or {}
    return Rank(
        tier.get("name", "Unknown"),
        current.get("rr", 0) or 0,
        0,
        shields,
        tier.get("id"),
    )


def account_name(mmr: dict | None) -> tuple[str, str] | None:
    """The player's name and tag as they write it, from a v3 mmr payload."""
    account = ((mmr or {}).get("data") or {}).get("account") or {}
    if account.get("name") and account.get("tag"):
        return account["name"], account["tag"]
    return None


def saved_at(last_updated: str | None) -> datetime | None:
    """When a saved player was last updated. SQLite stores 'YYYY-MM-DD HH:MM:SS' UTC."""
    if not last_updated:
        return None
    try:
        return parse_time(last_updated.replace(" ", "T"))
    except ValueError:
        return None


def is_stale(last_updated: str | None, now: datetime, hours: int = 2) -> bool:
    """Whether a saved player is due a refresh."""
    moment = saved_at(last_updated)
    return moment is None or now - moment >= timedelta(hours=hours)


def sort_leaderboard(players: list[dict]) -> list[dict]:
    """Rated players, best rank then most RR first."""
    rated = [p for p in players if (p.get("rank") or "").lower() != "unrated"]
    return sorted(rated, key=lambda p: (rank_value(p["rank"]), p["elo"]), reverse=True)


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


@dataclass(frozen=True)
class MMRSummary:
    matches: list[dict]
    wins: int
    losses: int
    draws: int
    start_elo: int
    start_rank: str
    rr_change: int
    first_at: datetime
    last_at: datetime

    @property
    def win_rate(self) -> float:
        return self.wins / len(self.matches) if self.matches else 0.0


def summarize_mmr(history: list[dict], since: datetime) -> MMRSummary | None:
    """RR movement inside the window, or None if no matches were played in it."""
    inside = [m for m in history if parse_time(m["date"]) >= since]
    if not inside:
        return None
    before = next((m for m in history if parse_time(m["date"]) < since), None)
    start_elo = before["elo"] if before else inside[-1]["elo"]
    start_rank = (
        (before.get("tier") or {}).get("name", "Unknown") if before else "Unknown"
    )
    changes = [m.get("last_change", 0) for m in inside]
    return MMRSummary(
        matches=inside,
        wins=sum(c > 0 for c in changes),
        losses=sum(c < 0 for c in changes),
        draws=sum(c == 0 for c in changes),
        start_elo=start_elo,
        start_rank=start_rank,
        rr_change=inside[0]["elo"] - start_elo,
        first_at=parse_time(inside[-1]["date"]),
        last_at=parse_time(inside[0]["date"]),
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
    maps: dict = field(default_factory=lambda: defaultdict(lambda: [0, 0, 0]))
    # agent -> [matches, wins, kills, deaths]
    agents: dict = field(default_factory=lambda: defaultdict(lambda: [0, 0, 0, 0]))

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

    def top_agents(self, n: int = 3) -> list[tuple[str, int, float, float]]:
        """(agent, matches, win %, K/D), most played first."""
        rows = sorted(self.agents.items(), key=lambda kv: (-kv[1][0], kv[0]))[:n]
        return [
            (agent, games, ratio(wins, games) * 100, kd(kills, deaths))
            for agent, (games, wins, kills, deaths) in rows
        ]


def totals(matches: list[dict]) -> Totals:
    """Record, K/D/A, HS%, ACS and per-map W/L/D over v1 stored matches."""
    t = Totals()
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
        t.damage += (stats.get("damage") or {}).get("made", 0) or 0
        t.rounds += o.rounds
        index = ("win", "loss", "draw").index(o.result)
        t.wins += index == 0
        t.losses += index == 1
        t.draws += index == 2
        map_name = ((m.get("meta") or {}).get("map") or {}).get("name", "Unknown")
        t.maps[map_name][index] += 1
        agent = (stats.get("character") or {}).get("name") or "Unknown"
        a = t.agents[agent]
        a[0] += 1
        a[1] += index == 0
        a[2] += stats.get("kills", 0)
        a[3] += stats.get("deaths", 0)
    return t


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


def act_label(code: str | None) -> str:
    """'e9a2' -> 'Episode 9 Act 2'; unknown codes come back as they are."""
    if not code:
        return ""
    head, _, act = code.lower().partition("a")
    if head.startswith("e") and head[1:].isdigit() and act.isdigit():
        return f"Episode {int(head[1:])} Act {int(act)}"
    return code


def sparkline(values: list[int]) -> str:
    """A small ▁▂▃▄▅▆▇█ trend line for a list of numbers (oldest first)."""
    if not values:
        return ""
    bars = "▁▂▃▄▅▆▇█"
    low, high = min(values), max(values)
    span = high - low or 1
    return "".join(bars[round((v - low) / span * (len(bars) - 1))] for v in values)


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

    def placement(self, puuid: str) -> int | None:
        """1-10 by ACS across both teams."""
        order = sorted(self.acs, key=self.acs.get, reverse=True)
        return order.index(puuid) + 1 if puuid in order else None


def match_detail(details: dict) -> MatchDetail:
    """ACS per player and first bloods/deaths per player from a v2 match."""
    rounds_played = sum(match_scores(details)) or 1
    acs = {
        p["puuid"]: round(((p.get("stats") or {}).get("score", 0)) / rounds_played)
        for p in match_players(details)
        if p.get("puuid")
    }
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
    return MatchDetail(acs, dict(fb), dict(fd))


# ---------------- Players ----------------


def parse_players(text: str) -> list[tuple[str, str]]:
    """'name#tag, other#tag' -> [(name, tag), ...], lower-cased, bad entries skipped."""
    out = []
    for part in text.split(","):
        name, sep, tag = part.strip().partition("#")
        if sep and name.strip() and tag.strip() and "#" not in tag:
            out.append((name.strip().lower(), tag.strip().lower()))
    return list(dict.fromkeys(out))


# ---------------- Live matches (v4 /matches) ----------------


def _v4_first_kills(match: dict) -> tuple[dict[str, int], dict[str, int]]:
    """(first bloods, first deaths) per puuid from a v4 match's kill list."""
    first: dict[int, dict] = {}
    for kill in match.get("kills") or []:
        rnd = kill.get("round")
        if rnd is None:
            continue
        best = first.get(rnd)
        time_ms = kill.get("time_in_round_in_ms", float("inf"))
        if best is None or time_ms < best.get("time_in_round_in_ms", float("inf")):
            first[rnd] = kill
    fb, fd = defaultdict(int), defaultdict(int)
    for kill in first.values():
        killer = (kill.get("killer") or {}).get("puuid")
        victim = (kill.get("victim") or {}).get("puuid")
        if killer:
            fb[killer] += 1
        if victim:
            fd[victim] += 1
    return dict(fb), dict(fd)


def _v4_rounds(match: dict) -> dict[str, int]:
    """Rounds won per team, lower-case: {"red": 13, "blue": 9}."""
    return {
        (t.get("team_id") or "").lower(): (t.get("rounds") or {}).get("won", 0) or 0
        for t in match.get("teams") or []
        if t.get("team_id")
    }


def v4_player(match: dict, puuid: str | None = None, name: str = "", tag: str = ""):
    """The player in a v4 match, by puuid or else by name and tag (any case)."""
    for p in match.get("players") or []:
        if puuid and p.get("puuid") == puuid:
            return p
        if (
            not puuid
            and (p.get("name") or "").lower() == name.lower()
            and (p.get("tag") or "").lower() == tag.lower()
        ):
            return p
    return None


def from_v4(match: dict, puuid: str) -> dict | None:
    """One v4 match as a small record in the v1 stored-match shape (which the
    totals already read), plus a "detail" with every player's ACS and the
    first bloods/deaths. None if the player isn't in it."""
    me = v4_player(match, puuid)
    meta = match.get("metadata") or {}
    if me is None or not meta.get("match_id") or not meta.get("started_at"):
        return None
    stats = me.get("stats") or {}
    rounds = _v4_rounds(match)
    played = sum(rounds.values()) or 1
    fb, fd = _v4_first_kills(match)
    return {
        "meta": {
            "id": meta["match_id"],
            "mode": (meta.get("queue") or {}).get("name") or "Competitive",
            "map": {"name": (meta.get("map") or {}).get("name", "Unknown")},
            "season": {"short": (meta.get("season") or {}).get("short")},
            "started_at": meta["started_at"],
        },
        "stats": {
            "puuid": puuid,
            "team": me.get("team_id"),
            "kills": stats.get("kills", 0),
            "deaths": stats.get("deaths", 0),
            "assists": stats.get("assists", 0),
            "score": stats.get("score", 0),
            "shots": {
                "head": stats.get("headshots", 0),
                "body": stats.get("bodyshots", 0),
                "leg": stats.get("legshots", 0),
            },
            "damage": {"made": (stats.get("damage") or {}).get("dealt", 0)},
            "character": {"name": (me.get("agent") or {}).get("name", "Unknown")},
            "tier": (me.get("tier") or {}).get("id"),
        },
        "teams": rounds,
        "detail": {
            "acs": {
                p["puuid"]: round(((p.get("stats") or {}).get("score", 0)) / played)
                for p in match.get("players") or []
                if p.get("puuid")
            },
            "first_bloods": fb,
            "first_deaths": fd,
        },
    }


def record_detail(record: dict) -> MatchDetail | None:
    detail = record.get("detail")
    if not detail:
        return None
    return MatchDetail(
        dict(detail.get("acs") or {}),
        dict(detail.get("first_bloods") or {}),
        dict(detail.get("first_deaths") or {}),
    )


def v4_scoreboard(match: dict) -> dict:
    """A v4 match in the v2 /match shape the scoreboard embed reads."""
    meta = match.get("metadata") or {}
    rounds = _v4_rounds(match)
    kill_rounds = defaultdict(list)
    for kill in match.get("kills") or []:
        kill_rounds[kill.get("round")].append(
            {
                "kill_time_in_round": kill.get("time_in_round_in_ms", 0),
                "killer_puuid": (kill.get("killer") or {}).get("puuid"),
                "victim_puuid": (kill.get("victim") or {}).get("puuid"),
            }
        )
    players = []
    for p in match.get("players") or []:
        stats = p.get("stats") or {}
        players.append(
            {
                "puuid": p.get("puuid"),
                "name": p.get("name"),
                "tag": p.get("tag"),
                "team": p.get("team_id"),
                "character": (p.get("agent") or {}).get("name", "Unknown"),
                "currenttier_patched": (p.get("tier") or {}).get("name", "Unrated"),
                "stats": {
                    key: stats.get(key, 0)
                    for key in (
                        "score",
                        "kills",
                        "deaths",
                        "assists",
                        "headshots",
                        "bodyshots",
                        "legshots",
                    )
                },  # fmt: skip
            }
        )
    return {
        "data": {
            "metadata": {
                "map": (meta.get("map") or {}).get("name"),
                "mode": (meta.get("queue") or {}).get("name"),
                "started_at": meta.get("started_at"),
            },
            "teams": {
                "red": {"rounds_won": rounds.get("red", 0)},
                "blue": {"rounds_won": rounds.get("blue", 0)},
            },
            "players": {"all_players": players},
            "rounds": [
                {"player_stats": [{"kill_events": kills}]}
                for _, kills in sorted(kill_rounds.items(), key=lambda kv: kv[0] or 0)
            ],
        }
    }
