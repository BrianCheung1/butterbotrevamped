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
"""

from collections import defaultdict

GAME_VERSION = 2  # saved games from here on carry each player's "x"
PISTOL_ROUNDS = (0, 12)  # first round of each half
TRADE_MS = 5000  # a teammate kills your killer within this: you were traded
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


def has_extras(game: dict) -> bool:
    """Saved with each player's extras (games from before, or with no round
    data, don't have them)."""
    return (game.get("v") or 0) >= GAME_VERSION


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
