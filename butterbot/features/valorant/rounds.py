"""Per-player numbers from a v4 game's rounds and kills, saved with the game
so /valorant stats can show maps, agents, guns, sides, KAST and clutches
without downloading anything again. Pure: no Discord, no database.

Each player's "x" (extras) in a saved game:
    atk, def      [rounds won, rounds played] on that side
    pistol        [won, played] of the two pistol rounds
    kast          rounds with a kill, an assist, survival or a trade
    multi         {"3": n, "4": n, "5": n} rounds with that many kills
    clutch        [won, played] rounds where they were the last one alive
    plants, defuses
    fb_won        rounds won after they got the first kill
    guns          {gun: [kills, rounds held, rounds won]}: "held" is the gun
                  in hand at the start of the round (bought, kept or picked
                  up); ability and melee kills count under ABILITIES and MELEE

Only Competitive games are saved, so the pistol rounds are rounds 0 and 12.

From version 3 a game also keeps a round log (round_log), saved apart from the
game (valorant_rounds) so loading stats doesn't read it. Players are numbers:
their place in the game's "players" list. One dict per round:
    w     winning team ("red" or "blue"); s its side ("atk" or "def")
    res   how it ended ("Elimination", "Defuse", "Detonate", ...)
    pl    [ms into the round, site, planter] or None; df [ms, defuser] or None
    e     per player: [loadout value, credits left, gun, armor] or None
    k     kills in order: [ms into the round, killer, victim, weapon, [assists]]
          (weapon: the gun's name; "Ability", "Bomb" etc. for other kills)
Positions, images and damage events are left out (most of the 400 KB).
"""

from collections import defaultdict
from dataclasses import dataclass, field

EXTRAS_VERSION = 2  # saved games from here on carry each player's "x"
GAME_VERSION = 3  # ... and a round log
PISTOL_ROUNDS = (0, 12)  # first round of each half
TRADE_MS = 5000  # a teammate kills your killer within this: you were traded
PI_SCORE = (3, 14)  # kills, deaths: a "π game" (3.14) if it's ever the score
BLAZE_SCORE = (4, 20)  # kills, deaths: a "4/20" if it's ever the score
GOOSE_EGG_DEATHS = 10  # a goose egg: 0 kills, with at least this many deaths
ABILITIES = "Abilities"
MELEE = "Melee"
SIDES = {"attacker": "atk", "defender": "def"}  # winning_team_role, lowercased


def _puuid(who: dict | None) -> str | None:
    return (who or {}).get("puuid")


def _at(kill: dict) -> float:
    """When in the round a kill happened (ms); one with no time counts as last."""
    at = kill.get("time_in_round_in_ms")
    return float("inf") if at is None else at


def first_kills(match: dict) -> dict[int, dict]:
    """Each round's first kill."""
    first: dict[int, dict] = {}
    for kill in match.get("kills") or []:
        rnd = kill.get("round")
        if rnd is not None and (rnd not in first or _at(kill) < _at(first[rnd])):
            first[rnd] = kill
    return first


def _kills_by_round(match: dict) -> dict[int, list[dict]]:
    rounds: dict[int, list[dict]] = defaultdict(list)
    for kill in match.get("kills") or []:
        if kill.get("round") is not None:
            rounds[kill["round"]].append(kill)
    for kills in rounds.values():
        kills.sort(key=_at)
    return rounds


def _spike(kill: dict) -> bool:
    """A death to the spike: it comes once the round is already decided."""
    return ((kill.get("weapon") or {}).get("type") or "").lower() == "bomb"


def _gun(kill: dict) -> str | None:
    weapon = kill.get("weapon") or {}
    if (weapon.get("type") or "").lower() == "ability":
        return ABILITIES
    name = None if _spike(kill) else weapon.get("name")
    if not name:
        return None
    return MELEE if name.lower() == "melee" else name


def _blank() -> dict:
    return {
        "atk": [0, 0], "def": [0, 0], "pistol": [0, 0], "kast": 0,
        "multi": {}, "clutch": [0, 0], "plants": 0, "defuses": 0, "fb_won": 0,
        "guns": {},
    }  # fmt: skip


def player_extras(match: dict) -> dict[str, dict]:
    """puuid -> extras (see the module docstring) for every player."""
    team = {
        p["puuid"]: (p.get("team_id") or "").lower()
        for p in match.get("players") or []
        if p.get("puuid")
    }
    out = {puuid: _blank() for puuid in team}
    kills_in = _kills_by_round(match)
    openers = first_kills(match)
    for rnd in match.get("rounds") or []:
        number = rnd.get("id")
        winner = (rnd.get("winning_team") or "").lower()
        winner_side = SIDES.get((rnd.get("winning_team_role") or "").lower())
        kills = kills_in.get(number, [])
        _sides_and_pistols(out, team, number, winner, winner_side)
        _objectives(out, rnd)
        _guns_held(out, team, rnd, winner)
        _kast_and_multikills(out, team, kills)
        _clutches(out, team, kills, winner)
        killer = _puuid((openers.get(number) or {}).get("killer"))
        if killer in out and team[killer] == winner:
            out[killer]["fb_won"] += 1
    for kill in match.get("kills") or []:
        killer, gun = _puuid(kill.get("killer")), _gun(kill)
        victim = _puuid(kill.get("victim"))
        if killer in out and gun and team[killer] != team.get(victim):
            out[killer]["guns"].setdefault(gun, [0, 0, 0])[0] += 1
    return out


def _sides_and_pistols(out, team, number, winner, winner_side) -> None:
    if winner_side is None:
        return
    loser_side = "def" if winner_side == "atk" else "atk"
    for puuid, mine in team.items():
        won = mine == winner
        side = winner_side if won else loser_side
        out[puuid][side][1] += 1
        out[puuid][side][0] += won
        if number in PISTOL_ROUNDS:
            out[puuid]["pistol"][1] += 1
            out[puuid]["pistol"][0] += won


def _objectives(out, rnd) -> None:
    for event, key in (("plant", "plants"), ("defuse", "defuses")):
        who = _puuid((rnd.get(event) or {}).get("player"))
        if who in out:
            out[who][key] += 1


def _guns_held(out, team, rnd, winner) -> None:
    for row in rnd.get("stats") or []:
        puuid = _puuid(row.get("player"))
        gun = (((row.get("economy") or {}).get("weapon")) or {}).get("name")
        if puuid in out and gun:
            entry = out[puuid]["guns"].setdefault(gun, [0, 0, 0])
            entry[1] += 1
            entry[2] += team[puuid] == winner


def _kast_and_multikills(out, team, kills) -> None:
    killed, assisted, died, traded = defaultdict(int), set(), {}, set()
    for kill in kills:
        killer, victim = _puuid(kill.get("killer")), _puuid(kill.get("victim"))
        at = _at(kill)
        if killer and victim and team.get(killer) != team.get(victim):
            killed[killer] += 1
        assisted.update(_puuid(a) for a in kill.get("assistants") or [])
        # This kill trades anyone the victim killed in the last TRADE_MS.
        for dead, (by, when) in died.items():
            in_time = when != float("inf") and at - when <= TRADE_MS
            if by == victim and in_time and team.get(killer) == team.get(dead):
                traded.add(dead)
        if victim:
            died[victim] = (killer, at)
    for puuid in out:
        if killed[puuid] or puuid in assisted or puuid not in died or puuid in traded:
            out[puuid]["kast"] += 1
        if killed[puuid] >= 3:
            n = str(min(killed[puuid], 5))
            out[puuid]["multi"][n] = out[puuid]["multi"].get(n, 0) + 1


def _clutches(out, team, kills, winner) -> None:
    """A clutch: the first player left alone on their team with an enemy still
    alive (once it's a 1v1, the other player isn't clutching: they still had
    teammates when it began). Spike deaths come after the round is decided."""
    alive = {puuid: True for puuid in team}
    for kill in kills:
        if _spike(kill):
            continue
        victim = _puuid(kill.get("victim"))
        if victim not in alive:
            continue
        alive[victim] = False
        for side in set(team.values()):
            left = [p for p, t in team.items() if t == side and alive[p]]
            enemies = [p for p, t in team.items() if t != side and alive[p]]
            if len(left) == 1 and enemies:
                out[left[0]]["clutch"][1] += 1
                out[left[0]]["clutch"][0] += team[left[0]] == winner
                return


# A team's average loadout value at the start of a round (credits).
ECO_BELOW = 2000
FULL_BUY_FROM = 3900
BUYS = ("pistol", "eco", "force", "full")


def _buy(number: int, economy: list, mates: list[int]) -> str | None:
    """The kind of round for a team: pistol, eco, force or full buy."""
    if number in PISTOL_ROUNDS:
        return "pistol"
    values = [
        e[0]
        for i in mates
        if i < len(economy) and (e := economy[i]) and e[0] is not None
    ]
    if not values:
        return None
    average = sum(values) / len(values)
    if average < ECO_BELOW:
        return "eco"
    return "force" if average < FULL_BUY_FROM else "full"


def log_stats(log: list[dict], players: list[dict], puuid: str) -> dict | None:
    """One player's numbers from a game's round log (see the module
    docstring); `players` is the saved game's list, whose order the log uses.
        fd       [rounds lost, rounds] after they died first
        trade    [deaths traded, deaths]: a teammate killed their killer
                 within TRADE_MS
        tk       trade kills: they killed someone who'd just killed a teammate
        kills    their kills (spike deaths aside), for tk's share
        buy      {pistol/eco/force/full: [won, played]} by their team's buy
        site     {site: [won, planted]} when their team planted
        retake   [won, rounds] when the other team planted
        pi       1 if their score was 3 kills and 14 deaths at some moment
                 (a "π game"), else 0
        pi_end   1 if the game ended on that score (an exact π), else 0
        blaze    1 if their score was 4 kills and 20 deaths at some moment
        blaze_end  1 if the game ended on that score, else 0
        zero     1 if they ended the game with 0 kills and at least
                 GOOSE_EGG_DEATHS deaths (a goose egg), else 0
    None when they aren't in the game."""
    team = [(p.get("team") or "").lower() for p in players]
    me = next((i for i, p in enumerate(players) if p["puuid"] == puuid), None)
    if me is None:
        return None
    mine = team[me]
    mates = [i for i, t in enumerate(team) if t == mine]
    out = {"fd": [0, 0], "trade": [0, 0], "tk": 0, "kills": 0,
           "buy": {}, "site": {}, "retake": [0, 0],
           "pi": int(hit_score(log, team, me, PI_SCORE)),
           "pi_end": int(ended_on(players[me], PI_SCORE)),
           "blaze": int(hit_score(log, team, me, BLAZE_SCORE)),
           "blaze_end": int(ended_on(players[me], BLAZE_SCORE)),
           "zero": int(goose_egg(players[me]))}  # fmt: skip
    for number, rnd in enumerate(log):
        won = rnd.get("w") == mine
        kills = [k for k in rnd.get("k") or [] if k[3] != "Bomb"]
        out["kills"] += sum(k[1] == me and k[2] is not None for k in kills)
        if kills and kills[0][2] == me:
            out["fd"][0] += not won
            out["fd"][1] += 1
        _trades(out, kills, me, team)
        if buy := _buy(number, rnd.get("e") or [], mates):
            row = out["buy"].setdefault(buy, [0, 0])
            row[0] += won
            row[1] += 1
        if plant := rnd.get("pl"):
            planter = plant[2]
            if planter is not None and team[planter] == mine:
                row = out["site"].setdefault(plant[1] or "?", [0, 0])
            elif planter is not None:
                row = out["retake"]
            else:
                continue
            row[0] += won
            row[1] += 1
    return out


@dataclass
class PiCounts:
    pied: dict[tuple[str, str], int]  # games marked by (name, tag), lower-case
    games: int  # saved games with a tracked player in them
    puuids: set[str]  # the tracked players' puuids, as seen in those games
    last: dict[tuple[str, str], str] = field(default_factory=dict)  # newest one
    first: str | None = None  # the oldest game counted (a tracked player in it)
    exact: dict[tuple[str, str], int] = field(default_factory=dict)  # ended on it


# puuid, name, tag (lower-case), then its marks: pied, ended on π, hit 4/20,
# ended on 4/20, a goose egg; then first bloods, first deaths and the game's
# rounds (for the Openers boards); then match MVP, bottom frag of their team
# and last in the lobby (the MVP boards); then head, body and leg shots
PiPlayer = tuple[
    str, str, str, bool, bool, bool, bool, bool, int, int, int, bool, bool, bool,
    int, int, int,
]  # fmt: skip
PiGame = tuple[str, tuple[PiPlayer, ...]]  # start time (API format), pi_players
# Each score line's place in a PiPlayer: (hit it, ended on it); None when
# only the end counts
MARKS: dict[str, tuple[int, int | None]] = {
    "pi": (3, 4),
    "blaze": (5, 6),
    "zero": (7, None),
}
OPENERS = {"fb": 8, "fd": 9}  # first bloods and first deaths in a PiPlayer
ROUNDS_AT = 10  # the game's rounds in a PiPlayer
# Match MVP, bottom frag (their team's lowest score) and last in the lobby
PLACINGS = {"mvp": 11, "bottom": 12, "last": 13}
SHOTS = {"head": 14, "body": 15, "leg": 16}  # shots that hit, by where


def pi_players(game: dict, log: list[dict]) -> tuple[PiPlayer, ...]:
    """Everyone in a saved game and its score lines (see MARKS): whether they
    hit 3/14 and 4/20 (see hit_score), whether the game ended on each, and
    whether it was a goose egg, then their first bloods and first deaths and
    the game's rounds, then their placings (see placings), then their head,
    body and leg shots. Worked out once per game, as the game never changes
    once saved."""
    players = game["players"]
    team = [(p.get("team") or "").lower() for p in players]
    fb, fd = game.get("fb") or {}, game.get("fd") or {}
    played = sum((game.get("rounds") or {}).values())
    placed = placings(players, team)
    return tuple(
        (p["puuid"], p["name"].lower(), p["tag"].lower(),
         hit_score(log, team, i, PI_SCORE), ended_on(p, PI_SCORE),
         hit_score(log, team, i, BLAZE_SCORE), ended_on(p, BLAZE_SCORE),
         goose_egg(p), fb.get(p["puuid"], 0), fd.get(p["puuid"], 0), played,
         *placed[i], p.get("head") or 0, p.get("body") or 0, p.get("leg") or 0)
        for i, p in enumerate(players)
    )  # fmt: skip


def placings(players: list[dict], team: list[str]) -> list[tuple[bool, bool, bool]]:
    """Each player's (match MVP, bottom frag, last in the lobby) by combat
    score, as the scoreboard sorts: the top score of the lobby, the lowest of
    their team, the lowest of the lobby. Equal scores share it, as they
    share a place in /valorant stats (MatchDetail.placement).
    None of them when every score is the same (nothing to rank), and no
    bottom frag on a team whose scores are all the same or with no team."""
    scores = [p.get("score") or 0 for p in players]
    if len(set(scores)) < 2:
        return [(False, False, False)] * len(players)
    top, lowest = max(scores), min(scores)
    by_team: dict[str, list[int]] = {}
    for side, score in zip(team, scores, strict=True):
        by_team.setdefault(side, []).append(score)
    ranked = {
        side: min(mine) for side, mine in by_team.items() if side and len(set(mine)) > 1
    }  # the teams with someone at the bottom: their lowest score
    return [
        (score == top, ranked.get(side) == score, score == lowest)
        for side, score in zip(team, scores, strict=True)
    ]


def pi_counts(
    games: list[PiGame], tracked: set[tuple[str, str]], mark: str = "pi"
) -> PiCounts:
    """Games with a score line (`mark`, see MARKS) for each tracked (name,
    tag), lower-case, and when their newest one started, across saved games
    of (start time, pi_players). Players are matched by the puuid their name
    was seen with, so games from before a rename count."""
    hit, end = MARKS[mark]
    games = list(games)
    puuids = {
        puuid: (name, tag)
        for _, game in games
        for puuid, name, tag, *_ in game
        if (name, tag) in tracked
    }
    counts = dict.fromkeys(tracked, 0)
    exact: dict[tuple[str, str], int] = {}
    last: dict[tuple[str, str], str] = {}
    counted, first = 0, None
    for started, game in games:
        mine = [p for p in game if p[0] in puuids]
        if mine:
            counted += 1
            first = min(first or started, started)
        for p in mine:
            if p[hit]:
                key = puuids[p[0]]
                counts[key] += 1
                last[key] = max(last.get(key, started), started)
                if end is not None and p[end]:
                    exact[key] = exact.get(key, 0) + 1
    return PiCounts(counts, counted, set(puuids), last, first, exact)


# The boards ranked by share: (what's counted, what it's a share of, lowest
# first). Openers of rounds, placings of games, where shots hit of shots.
SHARE_BOARDS: dict[str, tuple[str, str, bool]] = {
    "fb": ("fb", "rounds", False),
    "fd": ("fd", "rounds", False),
    "mvp": ("mvp", "games", False),
    "bottom": ("bottom", "games", False),
    "last": ("last", "games", False),
    "hs": ("head", "shots", False),
    "hs_low": ("head", "shots", True),
    "body": ("body", "shots", False),
    "body_low": ("body", "shots", True),
}


@dataclass
class Shares:
    """One tracked player's openers and placings across saved games, for the
    boards ranked by share (of rounds for openers, of games for placings)."""

    games: int = 0
    rounds: int = 0
    fb: int = 0  # rounds they got the first kill
    fd: int = 0  # rounds they died first
    mvp: int = 0  # games they were match MVP
    bottom: int = 0  # games they were their team's bottom frag
    last: int = 0  # games they were last in the lobby
    head: int = 0  # shots that hit, by where (for headshot and body shot %)
    body: int = 0
    leg: int = 0

    @property
    def shots(self) -> int:
        return self.head + self.body + self.leg


def share_counts(
    games: list[PiGame], tracked: set[tuple[str, str]]
) -> dict[tuple[str, str], Shares]:
    """First bloods, first deaths, placings, shots, games and rounds for
    each tracked (name, tag), lower-case, matched by puuid like pi_counts
    (games from before a rename count)."""
    games = list(games)
    puuids = {
        puuid: (name, tag)
        for _, game in games
        for puuid, name, tag, *_ in game
        if (name, tag) in tracked
    }
    out: dict[tuple[str, str], Shares] = {}
    for _, game in games:
        for p in game:
            if p[0] in puuids and len(p) > SHOTS["leg"]:
                o = out.setdefault(puuids[p[0]], Shares())
                o.games += 1
                o.rounds += p[ROUNDS_AT]
                for mark, at in (*OPENERS.items(), *PLACINGS.items(), *SHOTS.items()):
                    setattr(o, mark, getattr(o, mark) + p[at])
    return out


def ended_on(player: dict, score: tuple[int, int]) -> bool:
    """Whether a saved game's player ended it at exactly `score` (kills,
    deaths: the scoreboard's numbers, which a replay of the kills always
    matches)."""
    return (player.get("kills"), player.get("deaths")) == score


def goose_egg(player: dict) -> bool:
    """Whether a saved game's player ended it with 0 kills after dying at
    least GOOSE_EGG_DEATHS times: proof they stayed and played, so a player
    who left early or a game cut short by a surrender doesn't count."""
    return player.get("kills") == 0 and (player.get("deaths") or 0) >= GOOSE_EGG_DEATHS


def hit_score(
    log: list[dict], team: list[str], me: int, score: tuple[int, int]
) -> bool:
    """Whether player `me` stood at `score` (kills, deaths) at any moment of
    the game, the final score included, replaying its kills in order. Counted
    like the scoreboard (checked against every saved game): a kill is an enemy
    killed; a death is any death but one to the spike, which the scoreboard
    leaves out; a team kill is a death for the victim and no kill for the
    killer."""
    kills = deaths = 0
    for rnd in log:
        in_order = sorted(
            rnd.get("k") or [], key=lambda k: float("inf") if k[0] is None else k[0]
        )
        for _at, killer, victim, weapon, *_ in in_order:
            if weapon == "Bomb":
                continue
            if victim == me:
                deaths += 1
            elif killer == me and victim is not None and team[victim] != team[me]:
                kills += 1
            else:
                continue
            if (kills, deaths) == score:
                return True
    return False


def _trades(out: dict, kills: list, me: int, team: list[str]) -> None:
    """Their deaths that were traded, and their kills that traded a teammate."""

    def soon(first, then) -> bool:
        """Within TRADE_MS; a kill with no time can't be a trade."""
        if first[0] is None or then[0] is None:
            return False
        return then[0] - first[0] <= TRADE_MS

    for i, kill in enumerate(kills):
        killer, victim = kill[1], kill[2]
        if killer is None or victim is None:
            continue
        if victim == me:
            out["trade"][1] += 1
            out["trade"][0] += any(
                k[2] == killer and k[1] is not None and team[k[1]] == team[me]
                for k in kills[i + 1 :]
                if soon(kill, k)
            )
        elif killer == me:
            out["tk"] += any(
                k[1] == victim and k[2] is not None and team[k[2]] == team[me]
                for k in kills[:i]
                if soon(k, kill)
            )


def has_extras(game: dict) -> bool:
    """Saved with each player's extras (games from before, or with no round
    data, don't have them)."""
    return (game.get("v") or 0) >= EXTRAS_VERSION


def is_current(game: dict) -> bool:
    """Saved with everything the bot keeps now, round log included."""
    return (game.get("v") or 0) >= GAME_VERSION


def _weapon(kill: dict) -> str | None:
    weapon = kill.get("weapon") or {}
    kind = weapon.get("type") or ""
    return weapon.get("name") if kind.lower() == "weapon" else (kind or None)


def round_log(match: dict, order: list[str]) -> list[dict]:
    """The round log (see the module docstring) for a v4 match; `order` is
    the saved players' puuids, whose positions stand for them."""
    index = {puuid: i for i, puuid in enumerate(order)}

    def who(player: dict | None) -> int | None:
        return index.get(_puuid(player))

    kills_in = _kills_by_round(match)
    log = []
    for rnd in match.get("rounds") or []:
        economy: list = [None] * len(order)
        for row in rnd.get("stats") or []:
            at, eco = who(row.get("player")), row.get("economy") or {}
            if at is not None and eco:
                economy[at] = [
                    eco.get("loadout_value"),
                    eco.get("remaining"),
                    (eco.get("weapon") or {}).get("name"),
                    (eco.get("armor") or {}).get("name"),
                ]
        plant, defuse = rnd.get("plant") or {}, rnd.get("defuse") or {}
        log.append({
            "w": (rnd.get("winning_team") or "").lower(),
            "s": SIDES.get((rnd.get("winning_team_role") or "").lower()),
            "res": rnd.get("result"),
            "pl": [plant.get("round_time_in_ms"), plant.get("site"),
                   who(plant.get("player"))] if plant else None,
            "df": [defuse.get("round_time_in_ms"), who(defuse.get("player"))]
            if defuse else None,
            "e": economy,
            "k": [
                [k.get("time_in_round_in_ms"), who(k.get("killer")),
                 who(k.get("victim")), _weapon(k),
                 [i for a in k.get("assistants") or [] if (i := who(a)) is not None]]
                for k in kills_in.get(rnd.get("id"), [])
            ],
        })  # fmt: skip
    return log


def merge(into: dict, extras: dict) -> dict:
    """Add one game's extras into a running total (lists add item by item,
    dicts by key, numbers as numbers)."""
    for key, value in extras.items():
        if isinstance(value, dict):
            merge(into.setdefault(key, {}), value)
        elif isinstance(value, list):
            have = into.setdefault(key, [0] * len(value))
            into[key] = [a + b for a, b in zip(have, value, strict=True)]
        else:
            into[key] = into.get(key, 0) + value
    return into
