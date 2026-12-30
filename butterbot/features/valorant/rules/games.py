"""Valorant saved games (v4 /matches, /match): compact games, scoreboards and history. No Discord or HTTP code."""

from collections import defaultdict
from datetime import UTC, datetime

from butterbot.features.valorant import rounds
from butterbot.features.valorant.rules.matches import MatchDetail
from butterbot.features.valorant.rules.ranks import parse_time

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
        {p["puuid"]: p["score"] for p in players},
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
            "scores": detail.scores,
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
        dict(detail.get("scores") or {}),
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
