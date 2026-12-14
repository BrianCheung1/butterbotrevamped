"""TFT games, ranks and totals: no Discord, no database.

A saved game is compact JSON with all 8 players. Riot's ids (TFT17_Jinx,
TFT_Item_InfinityEdge) are kept as they are and named on display through the
Community Dragon name map, falling back to a tidied-up id.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote

from butterbot.core.clock import to_db_time

GAME_VERSION = 1
# Queue choice -> (label, Riot queue ids; empty: every queue).
QUEUES = {
    "ranked": ("Ranked", (1100,)),
    "normal": ("Normal", (1090,)),
    "hyper": ("Hyper Roll", (1130,)),
    "double": ("Double Up", (1160,)),
    "all": ("All queues", ()),
}
DEFAULT_QUEUE = "ranked"
TOP_FOUR = 4
CORE_SHARE = 0.5  # a comp's core units are on the board in half its games or more
ITEMS_SHOWN = 3  # most built items per unit
TIERS = ("IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND",
         "MASTER", "GRANDMASTER", "CHALLENGER")  # fmt: skip
APEX = {"MASTER", "GRANDMASTER", "CHALLENGER"}  # no divisions
DIVISIONS = ("IV", "III", "II", "I")
# Set 19 ids look like DA_Nasus19, DA_19_Ahri, DA_KDA19_Emblem.
PREFIX = re.compile(r"^(DA_(\d+_)?|TFT\d*_)?(Item_|Augment_|TeamupAugment_)?")
SET_SUFFIX = re.compile(r"(?<=[A-Za-z])\d+(?=_|$)")


def queue_label(queue: str) -> str:
    return QUEUES.get(queue, QUEUES[DEFAULT_QUEUE])[0]


def queue_name(queue_id: int | None) -> str:
    """A game's queue, e.g. 'Ranked'."""
    for label, ids in QUEUES.values():
        if queue_id in ids:
            return label
    return "TFT"


def in_queue(game: dict, queue: str) -> bool:
    ids = QUEUES.get(queue, QUEUES[DEFAULT_QUEUE])[1]
    return not ids or game.get("queue") in ids


# ---------------- Names ----------------


def tidy(api_name: str) -> str:
    """A readable name from an id with no known name: 'TFT17_MissFortune' ->
    'Miss Fortune', 'DA_KDA19_Emblem' -> 'KDA Emblem'."""
    core = SET_SUFFIX.sub("", PREFIX.sub("", api_name or ""))
    core = core.removesuffix("_UniqueTrait").replace("_", " ")
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", core).strip() or api_name


def named(names: dict[str, str], api_name: str) -> str:
    return names.get(api_name) or tidy(api_name)


# ---------------- Saved games ----------------


def compact_game(raw: dict) -> dict | None:
    """Riot's match JSON -> the saved game (None if it isn't a finished game)."""
    info, meta = raw.get("info") or {}, raw.get("metadata") or {}
    match_id, started = meta.get("match_id"), info.get("game_datetime")
    if not match_id or not started or not info.get("participants"):
        return None
    players = []
    for p in info["participants"]:
        players.append(
            {
                "puuid": p.get("puuid", ""),
                "name": p.get("riotIdGameName") or "",
                "tag": p.get("riotIdTagline") or "",
                "place": p.get("placement", 0),
                "level": p.get("level", 0),
                "gold": p.get("gold_left", 0),
                "damage": p.get("total_damage_to_players", 0),
                "round": p.get("last_round", 0),
                "augments": list(p.get("augments") or []),
                # Only traits that were active, strongest first.
                "traits": sorted(
                    (
                        [t["name"], t.get("num_units", 0), t.get("style", 0)]
                        for t in p.get("traits") or []
                        if t.get("style", 0) > 0 and t.get("name")
                    ),
                    key=lambda t: (-t[1], -t[2], t[0]),
                ),
                "units": [
                    [
                        u.get("character_id", ""),
                        u.get("tier", 1),
                        list(u.get("itemNames") or []),
                        u.get("rarity", 0),
                    ]
                    for u in p.get("units") or []
                ],
            }
        )
    players.sort(key=lambda p: p["place"])
    return {
        "v": GAME_VERSION,
        "id": match_id,
        "started_at": to_db_time(datetime.fromtimestamp(started / 1000, UTC)),
        "length": round(info.get("game_length") or 0),
        "queue": info.get("queue_id") or info.get("queueId"),
        "set": info.get("tft_set_number"),
        "players": players,
    }


def player_in(game: dict, puuid: str) -> dict | None:
    return next((p for p in game["players"] if p["puuid"] == puuid), None)


def _big_traits(player: dict, n: int) -> list:
    """The biggest traits (2+ units, else whatever there is), strongest first."""
    return ([t for t in player["traits"] if t[1] >= 2] or player["traits"])[:n]


def comp(player: dict, names: dict[str, str], n: int = 2) -> str:
    """One board's comp: its biggest traits, e.g. '6 Bruiser • 2 Sniper'."""
    return " • ".join(
        f"{units} {named(names, tid)}" for tid, units, _ in _big_traits(player, n)
    )


def comp_key(player: dict) -> tuple[str, ...]:
    """The comp a board counts as: its two biggest traits, whatever their size, so
    '6 Bruiser • 2 Sniper' and '4 Bruiser • 3 Sniper' are one comp."""
    return tuple(tid for tid, _, _ in _big_traits(player, 2))


def comp_label(key: tuple[str, ...], names: dict[str, str]) -> str:
    return " • ".join(named(names, tid) for tid in key)


# ---------------- Totals ----------------


@dataclass(frozen=True)
class Totals:
    placements: tuple[int, ...]  # newest first

    @property
    def games(self) -> int:
        return len(self.placements)

    @property
    def average(self) -> float | None:
        return sum(self.placements) / self.games if self.games else None

    @property
    def top_four(self) -> int:
        return sum(1 for p in self.placements if p <= TOP_FOUR)

    @property
    def firsts(self) -> int:
        return sum(1 for p in self.placements if p == 1)

    @property
    def top_four_rate(self) -> float:
        return self.top_four / self.games * 100 if self.games else 0.0

    def spread(self) -> list[int]:
        """How many times each place, 1st to 8th."""
        return [self.placements.count(place) for place in range(1, 9)]


def totals(games: list[dict], puuid: str) -> Totals:
    places = [p["place"] for g in games if (p := player_in(g, puuid))]
    return Totals(tuple(places))


def _top(counter: Counter, n: int) -> list[tuple[str, int]]:
    """The n most common, ties by name so the order never changes."""
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n]


@dataclass(frozen=True)
class CompStats:
    key: tuple[str, ...]  # trait ids, see comp_key
    totals: Totals
    games: tuple[dict, ...]  # newest first
    units: tuple[tuple[str, int], ...]  # unit id, games it was on the board
    items: dict[str, tuple[tuple[str, int], ...]]  # unit id -> its items, most first

    def core(self, share: float = CORE_SHARE) -> list[tuple[str, int]]:
        """Units on the board in at least `share` of the comp's games."""
        return [(u, n) for u, n in self.units if n >= share * self.totals.games]


def comps(games: list[dict], puuid: str) -> list[CompStats]:
    """Each comp the player played, most played first (then best average)."""
    groups: dict[tuple[str, ...], list[tuple[dict, dict]]] = defaultdict(list)
    for game in games:
        if me := player_in(game, puuid):
            groups[comp_key(me)].append((game, me))
    found = []
    for key, entries in groups.items():
        units: Counter = Counter()
        items: dict[str, Counter] = defaultdict(Counter)
        for _, me in entries:
            units.update({u[0] for u in me["units"]})
            for uid, _, held, _ in me["units"]:
                items[uid].update(held)
        found.append(
            CompStats(
                key=key,
                totals=Totals(tuple(me["place"] for _, me in entries)),
                games=tuple(game for game, _ in entries),
                units=tuple(_top(units, len(units))),
                items={u: tuple(_top(c, ITEMS_SHOWN)) for u, c in items.items() if c},
            )
        )
    return sorted(found, key=lambda c: (-c.totals.games, c.totals.average, c.key))


@dataclass(frozen=True)
class UnitStats:
    unit: str
    totals: Totals  # places in the games the unit was on the board
    three_stars: int
    items: tuple[tuple[str, int], ...]  # most built first


def units(games: list[dict], puuid: str) -> list[UnitStats]:
    """Each unit the player fielded, most played first (then best average)."""
    places: dict[str, list[int]] = defaultdict(list)
    three: Counter = Counter()
    items: dict[str, Counter] = defaultdict(Counter)
    for game in games:
        if not (me := player_in(game, puuid)):
            continue
        for uid in {u[0] for u in me["units"]}:
            places[uid].append(me["place"])
        for uid, tier, held, _ in me["units"]:
            three[uid] += tier >= 3
            items[uid].update(held)
    found = [
        UnitStats(
            uid, Totals(tuple(p)), three[uid], tuple(_top(items[uid], ITEMS_SHOWN))
        )
        for uid, p in places.items()
    ]
    return sorted(found, key=lambda u: (-u.totals.games, u.totals.average, u.unit))


# ---------------- Ranks ----------------


@dataclass(frozen=True)
class Rank:
    tier: str  # "GOLD"
    division: str  # "II"; "" for Master and up
    lp: int
    wins: int
    losses: int

    @property
    def label(self) -> str:
        name = self.tier.title()
        return f"{name} {self.division}" if self.division else name

    @property
    def games(self) -> int:
        return self.wins + self.losses


def rank_score(label: str | None, lp: int | None) -> int | None:
    """A number to sort saved ranks by ('Gold II', 45 LP); None if unranked.
    Each tier is 400 points (4 divisions of 100 LP); Master and up count LP."""
    if not label:
        return None
    tier, _, division = label.upper().partition(" ")
    if tier not in TIERS:
        return None
    base = TIERS.index(tier) * 400
    if tier in APEX:
        return TIERS.index("MASTER") * 400 + (lp or 0)
    step = DIVISIONS.index(division) if division in DIVISIONS else 0
    return base + step * 100 + (lp or 0)


def board(players: list[dict]) -> list[dict]:
    """Ranked players, best first (ties by name)."""
    ranked = [p for p in players if rank_score(p["rank"], p["lp"]) is not None]
    return sorted(
        ranked, key=lambda p: (-rank_score(p["rank"], p["lp"]), p["name"], p["tag"])
    )


def parse_rank(entries: list[dict] | None) -> Rank | None:
    """The ranked TFT entry from league-v1 (None if unranked this set)."""
    for e in entries or []:
        if e.get("queueType") == "RANKED_TFT" and e.get("tier"):
            tier = e["tier"].upper()
            return Rank(
                tier,
                "" if tier in APEX else e.get("rank", ""),
                e.get("leaguePoints", 0),
                e.get("wins", 0),
                e.get("losses", 0),
            )
    return None


def tracker_link(name: str, tag: str, region: str) -> str:
    """The player's page on tactics.tools, for a link button."""
    return f"https://tactics.tools/player/{region}/{quote(name)}/{quote(tag)}"
