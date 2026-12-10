"""Valorant embeds: stats, scoreboard, MMR history, leaderboard, removals."""

import discord

from butterbot.core.embeds import BLANK, Color, Icon, clip, make
from butterbot.core.pagination import PaginatedView
from butterbot.features.valorant import rules
from butterbot.features.valorant.service import MMRReport, StatsReport

RED = discord.Color.from_rgb(220, 20, 60)
BLUE = discord.Color.from_rgb(65, 105, 225)
GREY = discord.Color.from_rgb(128, 128, 128)
RESULT_EMOJI = {"win": "✅", "loss": "❌", "draw": "➖"}
RECENT_SHOWN = 8
MAPS_SHOWN = 5
FIELD_LIMIT = 1024
PER_PAGE = 10


def player(name: str, tag: str) -> str:
    return f"{name}#{tag}"


# ---------------- /valorant stats ----------------


def _agent(stats: dict) -> str:
    character = stats.get("character") or {}
    return (
        character.get("name", "Unknown")
        if isinstance(character, dict)
        else str(character)
    )


def _recent_line(match: dict, report: StatsReport) -> str:
    meta = match.get("meta") or {}
    stats = match.get("stats") or {}
    shots = stats.get("shots") or {}
    o = rules.outcome(match)
    hs = rules.hs_percent(
        shots.get("head", 0), shots.get("body", 0), shots.get("leg", 0)
    )
    acs = round(rules.ratio(stats.get("score", 0), o.rounds))
    extra = ""
    detail = report.details.get(meta.get("id"))
    if detail and report.puuid:
        place = detail.placement(report.puuid)
        fb = detail.first_bloods.get(report.puuid, 0)
        fd = detail.first_deaths.get(report.puuid, 0)
        extra = (
            (f" • 📊 #{place}" if place else "")
            + (f" 🩸×{fb}" if fb else "")
            + (f" 💀×{fd}" if fd else "")
        )
    return (
        f"{RESULT_EMOJI[o.result]} **{(meta.get('map') or {}).get('name', 'Unknown')}** "
        f"({o.team_score}-{o.enemy_score}) • {_agent(stats)}\n"
        f"└ `{stats.get('kills', 0)}/{stats.get('deaths', 0)}/{stats.get('assists', 0)}`"
        f" • HS: {hs:.0f}% • ACS: {acs}{extra}"
    )


def stats_embed(report: StatsReport) -> discord.Embed:
    t = report.totals
    fb, fd, analysed = report.first_bloods()
    note = f" (from {analysed} matches)" if analysed < t.matches else ""
    embed = make(
        f"{Icon.STATS} {player(report.name, report.tag)}",
        description=(
            f"**Season {report.season}** • Last {report.hours} hours • "
            f"{t.matches} matches"
        ),
        color=Color.INFO,
        footer="🩸 = First Bloods | 💀 = First Deaths",
    )
    embed.add_field(
        name="🎯 Overall Performance",
        value=(
            f"**Record:** {t.wins}W - {t.losses}L - {t.draws}D ({t.win_rate:.1f}%)\n"
            f"**K/D/A:** {t.kills}/{t.deaths}/{t.assists} (KD: {t.kd:.2f})\n"
            f"**Headshot %:** {t.hs:.1f}%\n"
            f"**Avg Combat Score:** {t.acs:.0f}\n"
            f"**First Bloods:** {fb} 🩸 | **First Deaths:** {fd} 💀{note}"
        ),
        inline=False,
    )
    places = report.placements()
    if places:
        embed.add_field(
            name="📊 Placements",
            value=clip(
                f"**Per Match:** {' '.join(f'#{p}' for p in places)}\n"
                f"**Average:** #{sum(places) / len(places):.1f}",
                FIELD_LIMIT,
            ),
            inline=False,
        )
    maps = sorted(t.maps.items(), key=lambda kv: -sum(kv[1]))[:MAPS_SHOWN]
    if maps:
        embed.add_field(
            name="🗺️ Map Performance",
            value="\n".join(
                f"**{name}:** {w}-{lo}-{d} ({rules.ratio(w, w + lo + d) * 100:.0f}%)"
                for name, (w, lo, d) in maps
            ),
            inline=False,
        )
    lines, size = [], 0
    for match in report.matches[:RECENT_SHOWN]:
        line = _recent_line(match, report)
        if size + len(line) + 1 > FIELD_LIMIT:
            break
        lines.append(line)
        size += len(line) + 1
    embed.add_field(
        name="🔫 Recent Matches",
        value="\n".join(lines) or "No match data available.",
        inline=False,
    )
    return embed


def scoreboard_embed(details: dict | None, puuid: str | None) -> discord.Embed | None:
    """The full scoreboard of one match (v2 /match payload)."""
    if not details or not details.get("data"):
        return None
    data = details["data"]
    meta = data.get("metadata") or {}
    red, blue = rules.match_scores(details)
    rounds = red + blue
    parsed = rules.match_detail(details)
    if red > blue:
        result, color = f"Red Victory {red}-{blue}", RED
    elif blue > red:
        result, color = f"Blue Victory {blue}-{red}", BLUE
    else:
        result, color = f"Draw {red}-{blue}", GREY
    map_name = meta.get("map")
    map_name = map_name.get("name") if isinstance(map_name, dict) else map_name
    embed = make(
        f"🎮 {map_name or 'Unknown map'}",
        description=f"**{result}** • {meta.get('mode', 'Unknown')}",
        color=color,
        footer=(
            "➤ = You | # = ACS placement (1-10) | 🩸 = First Bloods | "
            f"💀 = First Deaths | Rounds: {rounds}"
        ),
    )
    if meta.get("started_at"):
        try:
            embed.timestamp = rules.parse_time(meta["started_at"])
        except ValueError:
            pass  # keep the default timestamp
    players = rules.match_players(details)

    def line(p: dict) -> str:
        stats = p.get("stats") or {}
        pid = p.get("puuid", "")
        hs = rules.hs_percent(
            stats.get("headshots", 0),
            stats.get("bodyshots", 0),
            stats.get("legshots", 0),
        )
        fb = parsed.first_bloods.get(pid, 0)
        fd = parsed.first_deaths.get(pid, 0)
        return (
            f"{'**➤**' if pid == puuid else '  '} "
            f"`{stats.get('kills', 0):2d}/{stats.get('deaths', 0):2d}/"
            f"{stats.get('assists', 0):2d}` **{p.get('name', '?')}#{p.get('tag', '')}**"
            f" | {_agent(p)} [{p.get('currenttier_patched', 'Unranked')}]\n"
            f"         HS: {hs:2.0f}% | ACS: {parsed.acs.get(pid, 0):3d} • "
            f"#{parsed.placement(pid) or '?'}"
            + (f" 🩸{fb}" if fb else "")
            + (f" 💀{fd}" if fd else "")
        )

    for team, emoji, score in (("red", "🔴", red), ("blue", "🔵", blue)):
        members = sorted(
            (p for p in players if (p.get("team") or "").lower() == team),
            key=lambda p: parsed.acs.get(p.get("puuid", ""), 0),
            reverse=True,
        )
        embed.add_field(
            name=f"{emoji} {team.title()} Team ({score})",
            value=clip(
                "\n".join(line(p) for p in members) or "No players", FIELD_LIMIT
            ),
            inline=False,
        )
    return embed


# ---------------- /valorant mmr ----------------


def _rr_rows(matches: list[dict]) -> list[str]:
    entries = []
    for m in matches:
        change = m.get("last_change", 0)
        emoji = "✅" if change > 0 else "❌" if change < 0 else "➖"
        entry = f"{emoji} ({change:+d})" if change else f"{emoji} (0)"
        if m.get("refunded_rr"):
            entry += f" ↩️ (+{m['refunded_rr']})"
        entries.append(entry)
    return ["  ".join(entries[i : i + 5]) for i in range(0, len(entries), 5)]


def _chunks(rows: list[str], limit: int = FIELD_LIMIT) -> list[str]:
    chunks, current, size = [], [], 0
    for row in rows:
        if current and size + len(row) + 1 > limit:
            chunks.append("\n".join(current))
            current, size = [], 0
        current.append(row)
        size += len(row) + 1
    if current:
        chunks.append("\n".join(current))
    return chunks


def mmr_pages(report: MMRReport) -> list[discord.Embed]:
    rank, s = report.rank, report.summary
    who = player(report.name, report.tag)
    if s is None:
        embed = make(
            f"🎯 {who}",
            description=f"No ranked matches in the last {report.hours} hours.",
            color=Color.INFO,
        )
        embed.add_field(name="Current Rank", value=rank.name)
        embed.add_field(name="Current RR", value=str(rank.rr))
        if rank.games_needed:
            embed.add_field(name="Placement Games Needed", value=str(rank.games_needed))
        return [embed]

    color = (
        Color.SUCCESS
        if s.rr_change > 0
        else Color.FAILURE
        if s.rr_change < 0
        else Color.INFO
    )
    first = make(
        f"🎯 {who} • last {report.hours} hours",
        description=(
            f"**{rank.name}** • {rank.rr} RR"
            + (f" • 🛡️ {rank.shields} shields" if rank.shields else "")
            + (
                f" • {rank.games_needed} placement games left"
                if rank.games_needed
                else ""
            )
        ),
        color=color,
        footer="↩️ = Refunded RR",
    )
    first.add_field(name="Matches", value=str(len(s.matches)))
    first.add_field(name="Record", value=f"{s.wins}W - {s.losses}L - {s.draws}D")
    first.add_field(name="Win rate", value=f"{s.win_rate * 100:.0f}%")
    first.add_field(name="RR change", value=f"**{s.rr_change:+d} RR**")
    first.add_field(name="Started at", value=f"{s.start_rank} • {s.start_elo % 100} RR")
    first.add_field(name=BLANK, value=BLANK)
    first.add_field(name="First match", value=discord.utils.format_dt(s.first_at, "t"))
    first.add_field(name="Latest match", value=discord.utils.format_dt(s.last_at, "t"))
    first.add_field(name=BLANK, value=BLANK)
    chunks = _chunks(_rr_rows(s.matches))
    first.add_field(name="RR changes (latest → oldest)", value=chunks[0], inline=False)
    pages = [first]
    for chunk in chunks[1:]:
        pages.append(
            make("RR changes (continued)", description=chunk, color=color,
                 footer="↩️ = Refunded RR")
        )  # fmt: skip
    return pages


class Pages(PaginatedView):
    """Pre-built pages; only the person who ran the command can turn them."""

    def __init__(self, pages: list[discord.Embed], interaction, timeout: float = 180):
        super().__init__(
            data=[None] * len(pages),
            interaction=interaction,
            pre_built_embeds=pages,
            timeout=timeout,
        )


# ---------------- /valorant leaderboard ----------------


class LeaderboardView(PaginatedView):
    """Pages of 10. With no interaction (the daily post) anyone can turn pages."""

    def __init__(self, players: list[dict], interaction=None, timeout: float = 300):
        super().__init__(
            players, interaction, entries_per_page=PER_PAGE, timeout=timeout
        )

    def generate_embed(self) -> discord.Embed:
        start = self.page * PER_PAGE
        rows = self.data[start : start + PER_PAGE]
        lines = []
        for i, p in enumerate(rows, start=start + 1):
            medal = Icon.MEDALS[i - 1] if i <= 3 else f"`{i:>2}.`"
            lines.append(
                f"{medal} **{player(p['name'], p['tag'])}** • {p['rank']} • {p['elo']} RR"
            )
        return make(
            f"{Icon.WIN} Valorant Leaderboard",
            description="\n".join(lines)
            or "No ranked players yet. Use `/valorant mmr` to add one.",
            color=Color.WARNING,
            footer=f"Page {self.page + 1}/{self.max_page + 1} • {len(self.data)} players",
        )


def placement_embed(entry: dict, position: int, total: int) -> discord.Embed:
    return make(
        f"{Icon.WIN} {player(entry['name'], entry['tag'])}",
        description=(
            f"**Rank:** {entry['rank']}\n**RR:** {entry['elo']}\n"
            f"**Position:** #{position} of {total}"
        ),
        color=Color.WARNING,
    )


# ---------------- Removals ----------------


def _names(players: list[tuple[str, str]], shown: int = 10) -> str:
    lines = [player(n, t) for n, t in players[:shown]]
    if len(players) > shown:
        lines.append(f"... and {len(players) - shown} more")
    return "\n".join(lines)


def removal_embed(
    removed: list[tuple[str, str]], missing: list[tuple[str, str]]
) -> discord.Embed:
    embed = make("🗑️ Valorant players removed", color=Color.WARNING)
    if removed:
        embed.add_field(
            name=f"✅ Removed ({len(removed)})", value=_names(removed), inline=False
        )
    if missing:
        embed.add_field(
            name=f"⚠️ Not found ({len(missing)})", value=_names(missing), inline=False
        )
    return embed
