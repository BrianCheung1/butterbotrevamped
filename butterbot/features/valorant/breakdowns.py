"""The /valorant stats Maps, Agents and Weapons tabs, and one map's or one
agent's page. Built from a StatsReport; views.StatsView shows them."""

import discord

from butterbot.core import embeds
from butterbot.core.app_emojis import labelled
from butterbot.core.embeds import Color, clip, make
from butterbot.features.valorant import icons, rounds, rules
from butterbot.features.valorant.service import StatsReport

FIELDS_SHOWN = 20  # maps or agents on one tab (Discord allows 25 fields)
LINES_SHOWN = 15  # guns on the Weapons tab
MIN_GAMES_FOR_BEST = 3  # a "best" map or agent needs this many games
MIN_ROUNDS_HELD = 3  # guns with no kills show once held this many rounds


def pct(value: float | None) -> str:
    return "–" if value is None else f"{value:.0f}%"


def games(n: int) -> str:
    return f"{n} game" if n == 1 else f"{n} games"


def summary(name: str, t: rules.Totals) -> str:
    """ "**Lotus** • 65 games • 49% wins • ACS 201": a map's or agent's line
    (pass the name with its icon and bold)."""
    return f"{name} • {games(t.matches)} • {t.win_rate:.0f}% wins • ACS {t.acs:.0f}"


def named(name: str, agent: bool) -> str:
    """A map or agent name in bold, the agent with their face."""
    return labelled(icons.agent(name) if agent else "", f"**{name}**")


def record(t: rules.Totals) -> str:
    return f"{embeds.pill(embeds.record(t.wins, t.losses, t.draws))} {t.win_rate:.0f}%"


def kda(t: rules.Totals) -> str:
    return "/".join(f"{t.per_game(v):.1f}" for v in (t.kills, t.deaths, t.assists))


def fb_per_game(t: rules.Totals) -> str | None:
    if not t.fb_games:
        return None
    return f"{rules.ratio(t.fb, t.fb_games):.1f}"


def placement(t: rules.Totals) -> str | None:
    """ "#5.2", the average lobby placement, or None without match details."""
    return f"#{t.avg_place:.1f}" if t.avg_place is not None else None


def from_games(part: int, total: int) -> str:
    """ " (from 3 of 5 games)" when a stat comes from only some of the games
    (the rest still downloading), else ""."""
    if not part or part >= total:
        return ""
    return f" (from {part} of {games(total)})"


def rounds_field(t: rules.Totals) -> tuple[str, str] | None:
    """The 🧭 Rounds field's name and value, or None before any round data."""
    if not (summary := rounds_summary(t)):
        return None
    return "🧭 Rounds" + from_games(t.extras_games, t.matches), summary


def numbers(t: rules.Totals) -> str:
    """K/D/A a game in a pill, then the key numbers in lined-up columns:
    record and win rate, KD and ACS, ADR and HS, DDΔ (per round)."""
    delta = t.dd_delta
    grid = embeds.table(
        [
            [
                "Record",
                embeds.record(t.wins, t.losses, t.draws),
                "Wins",
                pct(t.win_rate),
            ],
            ["KD", f"{t.kd:.2f}", "ACS", f"{t.acs:.0f}"],
            ["ADR", f"{t.adr:.0f}", "HS", f"{t.hs:.0f}%"],
            *([["DDΔ", f"{delta:+.0f}"]] if delta is not None else []),
        ]
    )
    return f"K/D/A {embeds.pill(kda(t))} a game\n{grid}"


GROUP_WIDTH = 8  # map and agent names cut to this in a table


def win_color(t: rules.Totals) -> str | None:
    """Green over 50% wins, red under (the Win column says the same)."""
    return None if t.win_rate == 50 else "green" if t.win_rate > 50 else "red"


def group_table(heading: str, breakdown: dict[str, rules.Totals]) -> str:
    """Maps or agents in lined-up columns: games, win rate, KD, ACS. Agents
    get their face in front of each row (embeds.icon_rows: no colours);
    maps, with no icons, a code block with wins green and losses red."""
    shown = list(breakdown.items())[:FIELDS_SHOWN]
    rows = [[heading, "Games", "Win", "KD", "ACS"]] + [
        [
            clip(name, GROUP_WIDTH),
            str(t.matches),
            pct(t.win_rate),
            f"{t.kd:.2f}",
            f"{t.acs:.0f}",
        ]
        for name, t in shown
    ]
    right = {1, 2, 3, 4}
    if heading == "Agent":
        faces = ["🧑‍🚀"] + [icons.agent(name) for name, _ in shown]
        return embeds.icon_rows(rows, faces, right)
    return embeds.table(
        rows, right=right, colors=[None] + [win_color(t) for _, t in shown]
    )


def rounds_summary(t: rules.Totals) -> str | None:
    """Sides, pistols, KAST, clutches, multi-kills and objectives, or None
    before any game has round data."""
    if not t.extras_games:
        return None
    x, n = t.extras, t.extras_games
    multi = x.get("multi") or {}
    won, played = x.get("clutch", [0, 0])
    per = (lambda v: str(v)) if n == 1 else (lambda v: f"{rules.ratio(v, n):.1f}")
    grid = embeds.table(
        [
            ["Attack", pct(t.rate("atk")), "Defense", pct(t.rate("def"))],
            ["Pistols", pct(t.rate("pistol")), "KAST", pct(t.kast)],
            ["Clutches", f"{won}/{played}", "Aces", str(multi.get("5", 0))],
            ["3K", str(multi.get("3", 0)), "4K", str(multi.get("4", 0))],
            ["Plants", per(x.get("plants", 0)), "Defuses", per(x.get("defuses", 0))],
        ]
    )
    note = "Clutches: won of times last alive" + (
        "" if n == 1 else " • Plants and defuses a game"
    )
    return grid + f"\n-# {note}" + (f"\n{buys}" if (buys := buys_line(t)) else "")


def _share(row: list[int] | None) -> str:
    """**60%** of [part, whole]."""
    return f"**{pct(rules.ratio(row[0], row[1]) * 100)}**" if row and row[1] else "–"


def first_death_lost(t: rules.Totals) -> str | None:
    row = t.log.get("fd")
    return _share(row) if row and row[1] else None


def trades_line(t: rules.Totals) -> str | None:
    """Trades both ways: their deaths a teammate traded (share of their
    deaths), and teammates' deaths they traded (share of their kills)."""
    row = t.log.get("trade")
    if not t.log_games or not row:
        return None
    lines = [f"Teammates traded your death **{row[0]}** times ({_share(row)})"]
    traded = t.log.get("tk", 0)
    kills = t.log.get("kills", 0)
    mine = f"You traded a teammate's death **{traded}** times"
    if kills:
        mine += f" ({_share([traded, kills])} of your kills)"
    return "\n".join(lines + [mine])


BUY_LABELS = {"eco": "Eco", "force": "Force", "full": "Full"}
BUY_BAR = 8  # the win bar's width, so a row fits a thread


def buys_line(t: rules.Totals) -> str | None:
    """Round win rate by their team's buy (pistols are already shown)."""
    buys = t.log.get("buy") or {}
    rows = [
        [label, embeds.progress_bar(row[0], row[1], BUY_BAR), str(row[1])]
        for key, label in BUY_LABELS.items()
        if (row := buys.get(key)) and row[1]
    ]
    if not rows:
        return None
    table = embeds.table([["Buy", "Rounds won", "Of"]] + rows, right={2})
    return "Rounds won by buy\n" + table


def spike_lines(t: rules.Totals) -> str | None:
    """Rounds won after planting on each site, and retakes, as a table."""
    sites = t.log.get("site") or {}
    rows = [
        [f"Planted {site}", pct(rules.ratio(*row) * 100), str(row[1])]
        for site, row in sorted(sites.items())
        if row[1]
    ]
    if (row := t.log.get("retake")) and row[1]:
        rows.append(["Retakes", pct(rules.ratio(*row) * 100), str(row[1])])
    if not rows:
        return None
    return embeds.table([["", "Won", "Rounds"]] + rows, right={1, 2})


def game_summary(t: rules.Totals) -> str | None:
    """One game's first bloods and deaths and its rounds (totals over just
    that game), or None when it has neither saved."""
    lines = []
    if t.fb_games:
        lines.append(
            f"First bloods {embeds.pill(str(t.fb))} • "
            f"First deaths {embeds.pill(str(t.fd))}"
        )
    if summary := rounds_summary(t):
        lines.append(summary)
    return clip("\n".join(lines), 1024) if lines else None


NOT_IN_FULL = "the rest aren't downloaded in full yet"  # All stored matches


def log_note(t: rules.Totals, all_time: bool = False) -> str | None:
    """Which games π, trades, buys and spike sites come from, when not all
    (on All stored matches: that the others aren't downloaded in full)."""
    if not t.log_games or t.log_games >= t.matches:
        return None
    note = f"π, trades, buys, spike sites: {t.log_games} of {games(t.matches)}"
    return f"{note} ({NOT_IN_FULL})" if all_time else note


def coverage_note(t: rules.Totals, all_time: bool = False) -> str | None:
    """Which games the round numbers come from, when it isn't all of them
    (more are coming; on All stored matches, some may never be)."""
    if t.extras_games >= t.matches:
        return None
    if not t.extras_games:
        return "Rounds, sides, guns: full games not saved yet"
    note = f"Rounds, sides, guns: {t.extras_games} of {games(t.matches)}"
    return f"{note} ({NOT_IN_FULL})" if all_time else f"{note} (more coming)"


def data_notes(t: rules.Totals, all_time: bool, overview: bool = False) -> list[str]:
    """The footer's notes on games without full data: one note when both
    kinds cover the same games ("Rounds, guns, π, trades, buys: 130 of 331").
    The overview leaves out "full games not saved yet" (it shows no rounds)."""
    partial = 0 < t.extras_games < t.matches
    if partial and t.extras_games == t.log_games:
        note = f"Rounds, guns, π, trades, buys: {t.log_games} of {games(t.matches)}"
        return [f"{note} ({NOT_IN_FULL})" if all_time else f"{note} (more coming)"]
    rounds = coverage_note(t, all_time) if t.extras_games or not overview else None
    return [n for n in (rounds, log_note(t, all_time)) if n]


def best(breakdown: dict[str, rules.Totals]) -> tuple[str, rules.Totals] | None:
    """The highest win rate among those with MIN_GAMES_FOR_BEST games (None
    when none has that many yet)."""
    enough = {k: t for k, t in breakdown.items() if t.matches >= MIN_GAMES_FOR_BEST}
    if not enough:
        return None
    return max(enough.items(), key=lambda kv: (kv[1].win_rate, kv[1].matches))


def most_played(
    breakdown: dict[str, rules.Totals],
) -> tuple[str, rules.Totals] | None:
    """The one with the most games (the better win rate on a tie)."""
    if not breakdown:
        return None
    return max(breakdown.items(), key=lambda kv: (kv[1].matches, kv[1].win_rate))


def guns(t: rules.Totals, n: int = LINES_SHOWN) -> list[str]:
    """One entry per gun, most kills first; ability and melee kills last.
    Each is short enough for a phone: kills and their share on the first
    line, the rounds it was the main gun and how they went in small text
    under it."""
    rows = (t.extras.get("guns") or {}).items()
    total = gun_kills(t) or 1
    shown = [
        (name, v) for name, v in rows
        if v[0] or v[1] >= MIN_ROUNDS_HELD
    ]  # fmt: skip
    special = (rounds.ABILITIES, rounds.MELEE)
    shown.sort(key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))
    # The top n guns, then ability and melee kills, which always show.
    shown = [kv for kv in shown if kv[0] not in special][:n] + [
        kv for kv in shown if kv[0] in special
    ]
    lines = []
    for name, (kills, held, won) in shown:
        share = kills / total * 100
        tiny = kills and share < 0.5
        noun = "kill" if kills == 1 else "kills"
        shown_name = labelled(icons.gun(name), f"**{name}**")
        line = (
            f"{shown_name} {embeds.pill(f'{kills} {noun}')} "
            f"{'<1' if tiny else f'{share:.0f}'}%"
        )
        if held:
            lost = held - won
            line += (
                f"\n-# Main gun in {held} rounds • {embeds.record(won, lost)} "
                f"• {won / held * 100:.0f}% won"
            )
        lines.append(line)
    return lines


def gun_kills(t: rules.Totals) -> int:
    """All kills with a gun, ability or melee: what each gun's % is out of."""
    return sum(v[0] for v in (t.extras.get("guns") or {}).values())


def guns_heading(t: rules.Totals) -> str:
    """ "**312** kills in all • % is each one's share" above a gun list."""
    total = gun_kills(t)
    noun = "kill" if total == 1 else "kills"
    return f"**{total}** {noun} in all • the % is each gun's share"


# ---------------- Tabs ----------------


def scope(report: StatsReport) -> str:
    """The period's name: "V26 Act 6", "Last 7 days", ..."""
    if report.period == "act" and report.season:
        label = rules.act_label(report.season)
        return f"{label} (last act played)" if report.current_act else label
    return rules.period_label(report.period)


def _tab(
    report: StatsReport,
    title: str,
    footer: str | None,
    totals: rules.Totals | None = None,
) -> discord.Embed:
    """A tab's embed; the footer notes games without round data among
    `totals` (default: the whole period)."""
    t = totals or report.totals
    notes = data_notes(t, report.period == "all")
    text = " • ".join(p for p in (scope(report), footer, *notes) if p)
    return make(title, color=Color.INFO, footer=text)


def _picks(breakdown: dict[str, rules.Totals], what: str, agent: bool) -> str:
    """The best and most played above a tab's table, one line each (an agent
    with their face: a table can't show one)."""
    parts = []
    for label, found in (
        ("⭐ Best", best(breakdown)),
        ("🔁 Most played", most_played(breakdown)),
    ):
        if found:
            parts.append(f"{label} {summary(named(found[0], agent), found[1])}")
    return "\n".join(parts) or f"No {what} yet"


def _group_embed(
    report: StatsReport, title: str, footer: str, heading: str, pick
) -> discord.Embed:
    breakdown = report.breakdown(pick)
    embed = _tab(report, title, footer)
    agent = pick is rules.agent_of
    embed.description = _picks(breakdown, heading.lower() + "s", agent)
    if breakdown:  # a field: in the description it'd share a row with the
        # rank picture and wrap on a phone
        embed.add_field(
            name=f"📋 Every {heading.lower()}",
            value=clip(group_table(heading, breakdown), 1024),
            inline=False,
        )
    return embed


def maps_embed(report: StatsReport, who: str) -> discord.Embed:
    return _group_embed(
        report,
        f"🗺️ {who} • Maps",
        "Pick a map below for agents, sides and guns",
        "Map",
        rules.map_of,
    )


def agents_embed(report: StatsReport, who: str) -> discord.Embed:
    return _group_embed(
        report,
        f"🧑‍🚀 {who} • Agents",
        "Pick an agent below for maps and rounds",
        "Agent",
        rules.agent_of,
    )


def weapons_embed(report: StatsReport, who: str) -> discord.Embed:
    lines = guns(report.totals)
    embed = _tab(report, f"🔫 {who} • Weapons", None)
    if lines:
        lines.insert(0, guns_heading(report.totals) + "\n")
    embed.description = clip(
        "\n".join(lines) if lines else "No gun data in this period yet.", 4096
    )
    return embed


def detail_embed(report: StatsReport, who: str, kind: str, key: str) -> discord.Embed:
    """One map (kind "map": its agents and guns) or one agent (kind "agent":
    its maps)."""
    pick, split, icon, other = (
        (rules.map_of, rules.agent_of, "🗺️", "🧑‍🚀 Agents")
        if kind == "map"
        else (rules.agent_of, rules.map_of, "🧑‍🚀", "🗺️ Maps")
    )
    matches = [m for m in report.matches if pick(m) == key]
    t = rules.totals(matches, report.details, report.puuid)
    summary = [f"{record(t)} in {games(t.matches)}", numbers(t)]
    openers = []
    if (fb := fb_per_game(t)) is not None:
        openers.append(f"First bloods {embeds.pill(fb)} a game")
    if place := placement(t):
        openers.append(f"Average place {embeds.pill(place)}")
        openers.append(f"MVP {embeds.pill(str(t.mvp))}")
    if openers:
        summary.append(" • ".join(openers))
    if kind == "agent":
        icon = icons.agent(key) or icon  # their face
    embed = _tab(report, f"{icon} {key} • {who}", None, t)
    embed.description = "\n".join(summary)
    if field := rounds_field(t):
        embed.add_field(name=field[0], value=field[1], inline=False)
    heading = "Agent" if split is rules.agent_of else "Map"
    embed.add_field(
        name=other,
        value=clip(group_table(heading, report.breakdown(split, matches)), 1024),
        inline=False,
    )
    if kind == "map" and (spike := spike_lines(t)):
        embed.add_field(name="💣 Spike", value=spike, inline=False)
    if kind == "map" and (top := guns(t, 3)):
        embed.add_field(
            name="🔫 Top guns" + from_games(t.extras_games, t.matches),
            value="\n".join([f"-# {guns_heading(t)}", *top]),
            inline=False,
        )
    return embed
