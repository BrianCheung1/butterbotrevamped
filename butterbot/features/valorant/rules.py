"""Valorant numbers and parsing, with no Discord or HTTP code.

Inputs are the HenrikDev API payloads (v1 stored-matches, v2 match, v2/v3 mmr)."""

import itertools
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from butterbot.features.valorant import rounds

DEFAULT_REGION = "na"

# /valorant stats periods: key -> (label, hours back or None). "act" is the
# latest act in the player's matches; "all" is every stored Competitive match.
PERIODS = {
    "session": ("Last 8 hours", 8),
    "day": ("Last 24 hours", 24),
    "week": ("Last 7 days", 24 * 7),
    "month": ("Last 30 days", 24 * 30),
    "act": ("This act", None),
    "all": ("All stored matches", None),
}
DEFAULT_PERIOD = "act"
# /valorant mmr periods: MMR history only reaches back so far.
MMR_PERIODS = {k: PERIODS[k] for k in ("session", "day", "week", "month")}
DEFAULT_MMR_PERIOD = "session"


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


IMMORTAL = 24  # competitive tier of Immortal 1: from here RR has no 100 cap


def tier_name(tier: int) -> str:
    """Competitive tier number -> 'Gold 3' (RANK_ORDER counts one higher)."""
    for name, value in RANK_ORDER.items():
        if value == tier + 1:
            return name.title()
    return "Unrated"


def elo_tier(elo: int) -> int:
    """The tier an elo falls in: Iron 1 is 0-99, then 100 a tier up to Immortal."""
    return min(max(elo, 0) // 100 + 3, IMMORTAL)


@dataclass(frozen=True)
class Rank:
    name: str
    rr: int
    games_needed: int = 0
    shields: int = 0
    tier: int | None = None  # competitive tier number, for the rank icon
    peak: str | None = None  # "Platinum 1 (V26 Act 2)"
    leaderboard: int | None = None  # Immortal and up: position in the region

    @property
    def to_next(self) -> int | None:
        """RR left to rank up, below Immortal (where RR isn't capped at 100)."""
        unranked = not self.tier or self.tier < 3  # 0 is Unrated, 3 is Iron 1
        if unranked or self.games_needed or self.tier >= IMMORTAL:
            return None
        return max(100 - self.rr, 0)


def parse_rank(mmr: dict) -> Rank:
    """The current rank from a v3 mmr payload ({"data": {"current": ...}})."""
    current = ((mmr or {}).get("data") or {}).get("current") or {}
    if not current:
        raise ValueError("MMR data has no current rank")
    games_needed = current.get("games_needed_for_rating", 0) or 0
    shields = current.get("rank_protection_shields", 0) or 0
    data = mmr["data"]
    extras = {
        "peak": _peak(data.get("peak")),
        "leaderboard": (current.get("leaderboard_placement") or {}).get("rank"),
    }
    if games_needed > 0:
        return Rank("Unrated", 0, games_needed, shields, **extras)
    tier = current.get("tier") or {}
    return Rank(
        tier.get("name", "Unknown"),
        current.get("rr", 0) or 0,
        0,
        shields,
        tier.get("id"),
        **extras,
    )


def _peak(peak: dict | None) -> str | None:
    """'Platinum 1 (V26 Act 2)' from v3 mmr's peak, or None."""
    name = ((peak or {}).get("tier") or {}).get("name")
    if not name:
        return None
    act = act_label((peak.get("season") or {}).get("short"))
    return f"{name} ({act})" if act else name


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


# From 2025 Riot names seasons by year: the API's episode 10 is V25, 11 is V26.
FIRST_YEAR_EPISODE = 10


def act_label(code: str | None) -> str:
    """'e11a6' -> 'V26 Act 6', 'e9a2' -> 'Episode 9 Act 2'; unknown codes come
    back as they are."""
    if not code:
        return ""
    head, _, act = code.lower().partition("a")
    if head.startswith("e") and head[1:].isdigit() and act.isdigit():
        episode, act = int(head[1:]), int(act)
        if episode >= FIRST_YEAR_EPISODE:
            return f"V{episode - FIRST_YEAR_EPISODE + 25} Act {act}"
        return f"Episode {episode} Act {act}"
    return code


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
    )


# ---------------- Players ----------------


def parse_players(text: str) -> list[tuple[str, str]]:
    """'name#tag, other#tag' -> [(name, tag), ...], lower-cased, bad entries skipped."""
    out = []
    for part in text.split(","):
        name, sep, tag = part.strip().partition("#")
        if sep and name.strip() and tag.strip() and "#" not in tag:
            out.append((name.strip().lower(), tag.strip().lower()))
    return list(dict.fromkeys(out))


# ---------------- Live games (v4 /matches, /match) ----------------
# Each game is saved once, compact, with all 10 players; a player's record and
# the scoreboard are built from it. Times are stored as API-style UTC strings
# ("2026-12-09T06:12:18.806Z") so they sort as text.


def api_time(moment: datetime) -> str:
    moment = moment.astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def api_time_ms(ms: int) -> str:
    return api_time(datetime.fromtimestamp(ms / 1000, UTC))


def _v4_first_kills(match: dict) -> tuple[dict[str, int], dict[str, int]]:
    """(first bloods, first deaths) per puuid from a v4 match's kill list."""
    fb, fd = defaultdict(int), defaultdict(int)
    for kill in rounds.first_kills(match).values():
        killer = (kill.get("killer") or {}).get("puuid")
        victim = (kill.get("victim") or {}).get("puuid")
        if killer:
            fb[killer] += 1
        if victim:
            fd[victim] += 1
    return dict(fb), dict(fd)


def compact_game(match: dict) -> dict | None:
    """A v4 match (about 500 KB) as the few KB the bot needs, or None if
    broken. Its round log, "r", is saved apart (valorant_rounds)."""
    meta = match.get("metadata") or {}
    if not meta.get("match_id") or not meta.get("started_at"):
        return None
    fb, fd = _v4_first_kills(match)
    # No round data (a trimmed answer): save without extras, so the
    # background job downloads the game again for them.
    extras = rounds.player_extras(match) if match.get("rounds") else {}
    players = []
    for p in match.get("players") or []:
        if not p.get("puuid"):
            continue
        stats = p.get("stats") or {}
        tier = p.get("tier") or {}
        players.append(
            {
                "puuid": p["puuid"],
                "name": p.get("name") or "?",
                "tag": p.get("tag") or "",
                "team": p.get("team_id") or "",
                "agent": (p.get("agent") or {}).get("name") or "Unknown",
                "tier": tier.get("id"),
                "rank": tier.get("name") or "Unrated",
                "score": stats.get("score", 0) or 0,
                "kills": stats.get("kills", 0) or 0,
                "deaths": stats.get("deaths", 0) or 0,
                "assists": stats.get("assists", 0) or 0,
                "head": stats.get("headshots", 0) or 0,
                "body": stats.get("bodyshots", 0) or 0,
                "leg": stats.get("legshots", 0) or 0,
                "damage": (stats.get("damage") or {}).get("dealt", 0) or 0,
                "received": (stats.get("damage") or {}).get("received", 0) or 0,
                "party": p.get("party_id"),
                "x": extras.get(p["puuid"]),
            }
        )
    game = {
        "id": meta["match_id"],
        "started_at": api_time(parse_time(meta["started_at"])),
        "season": (meta.get("season") or {}).get("short"),
        "map": (meta.get("map") or {}).get("name") or "Unknown",
        "mode": (meta.get("queue") or {}).get("name") or "Competitive",
        "rounds": {
            (t.get("team_id") or "").lower(): (t.get("rounds") or {}).get("won", 0) or 0
            for t in match.get("teams") or []
            if t.get("team_id")
        },
        "players": players,
        "fb": fb,
        "fd": fd,
    }
    if extras:
        game["v"] = rounds.GAME_VERSION
        game["r"] = rounds.round_log(match, [p["puuid"] for p in players])
    return game


def game_detail(game: dict) -> MatchDetail:
    played = sum(game["rounds"].values()) or 1
    players = game["players"]
    return MatchDetail(
        {p["puuid"]: round(p["score"] / played) for p in players},
        dict(game.get("fb") or {}),
        dict(game.get("fd") or {}),
        {p["puuid"]: (p.get("team") or "").lower() for p in players},
        {p["puuid"]: p.get("tier") for p in players},
        {p["puuid"]: p.get("party") for p in players},
        {p["puuid"]: f"{p.get('name') or '?'}#{p.get('tag') or ''}" for p in players},
    )


def record_for(game: dict, puuid: str, log: list[dict] | None = None) -> dict | None:
    """One player's view of a saved game, in the v1 stored-match shape the
    totals read, plus "detail" (every player's ACS, first bloods/deaths)."""
    me = next((p for p in game["players"] if p["puuid"] == puuid), None)
    if me is None:
        return None
    detail = game_detail(game)
    return {
        "meta": {
            "id": game["id"],
            "mode": game["mode"],
            "map": {"name": game["map"]},
            "season": {"short": game["season"]},
            "started_at": game["started_at"],
        },
        "stats": {
            "puuid": puuid,
            "team": me["team"],
            "kills": me["kills"],
            "deaths": me["deaths"],
            "assists": me["assists"],
            "score": me["score"],
            "shots": {"head": me["head"], "body": me["body"], "leg": me["leg"]},
            # Games saved before damage taken was kept don't have it.
            "damage": {"made": me["damage"], "received": me.get("received")},
            "character": {"name": me["agent"]},
            "tier": me["tier"],
            # Rounds, sides and guns: games saved before they were kept don't
            # have them until the background job downloads them again.
            "extras": me.get("x") if rounds.has_extras(game) else None,
            # Trades, buys and spike sites, from the game's round log.
            "log": rounds.log_stats(log, game["players"], puuid) if log else None,
        },
        "teams": dict(game["rounds"]),
        "detail": {
            "acs": detail.acs,
            "first_bloods": detail.first_bloods,
            "first_deaths": detail.first_deaths,
            "teams": detail.teams,
            "tiers": detail.tiers,
            "parties": detail.parties,
            "names": detail.names,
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
        dict(detail.get("teams") or {}),
        dict(detail.get("tiers") or {}),
        dict(detail.get("parties") or {}),
        dict(detail.get("names") or {}),
    )


def game_scoreboard(game: dict) -> dict:
    """A saved game in the v2 /match shape the scoreboard embed reads (first
    bloods come separately, from game_detail)."""
    return {
        "data": {
            "metadata": {
                "map": game["map"],
                "mode": game["mode"],
                "started_at": game["started_at"],
            },
            "teams": {
                "red": {"rounds_won": game["rounds"].get("red", 0)},
                "blue": {"rounds_won": game["rounds"].get("blue", 0)},
            },
            "players": {
                "all_players": [
                    {
                        "puuid": p["puuid"],
                        "name": p["name"],
                        "tag": p["tag"],
                        "team": p["team"],
                        "character": p["agent"],
                        "currenttier_patched": p["rank"],
                        "stats": {
                            "score": p["score"],
                            "kills": p["kills"],
                            "deaths": p["deaths"],
                            "assists": p["assists"],
                            "headshots": p["head"],
                            "bodyshots": p["body"],
                            "legshots": p["leg"],
                        },
                    }
                    for p in game["players"]
                ]
            },
            "rounds": [],
        }
    }


def history_entries(payload: dict) -> tuple[list[tuple[str, str]], int | None]:
    """Riot's match list (HenrikDev /v1/raw matchhistory): ([(match id, start
    time)], total games Riot lists)."""
    data = (payload or {}).get("data") or payload or {}
    out = []
    for row in data.get("History") or []:
        if row.get("MatchID") and row.get("GameStartTime"):
            out.append((row["MatchID"], api_time_ms(row["GameStartTime"])))
    total = data.get("Total")
    return out, total if isinstance(total, int) else None
