"""The /tft stats Comps and Units tabs, and one comp's page. Built from a
TftReport; views.TftStatsScreen shows them."""

import discord

from butterbot.core.clock import from_db_time
from butterbot.core.embeds import Color, Icon, clip, make, relative
from butterbot.features.tft import rules
from butterbot.features.tft.service import TftReport

COMPS_SHOWN = 10  # comps listed on the Comps tab (the menu offers up to 25)
COMPS_PICKED = 25  # Discord's limit for a menu
UNITS_SHOWN = 15
GAMES_SHOWN = 10  # a comp's games on its page
SEP = " │ "  # between stats; "•" stays between trait names
BOX_WIDTH = 10  # most boxes on a row of the "Every place" chart
RECENT_PER_LINE = 5
SUFFIX = {1: "st", 2: "nd", 3: "rd"}


def ordinal(n: int) -> str:
    """1st, 2nd, 3rd, 4th ... (places only go up to 8)."""
    return f"{n}{SUFFIX.get(n, 'th')}"


def place_icon(place: int) -> str:
    """🥇🥈🥉 for the top 3, 🟩 for 4th, 🟥 for 5th to 8th."""
    if 1 <= place <= len(Icon.MEDALS):
        return Icon.MEDALS[place - 1]
    return "🟩" if place == rules.TOP_FOUR else "🟥"


def player(name: str, tag: str) -> str:
    return f"{name}#{tag}"


def games(n: int) -> str:
    return f"{n} game" if n == 1 else f"{n} games"


def summary(t: rules.Totals, count: bool = True, bold: bool = True) -> str:
    """'5 games │ Avg **3.2** │ Top 4 **80%** │ Wins **1**' (a win is 1st place)."""
    b = "**" if bold else ""
    parts = [
        f"Avg {b}{t.average:.1f}{b}",
        f"Top 4 {b}{t.top_four_rate:.0f}%{b}",
        f"Wins {b}{t.firsts}{b}",
    ]
    return SEP.join(([games(t.games)] if count else []) + parts)


def boxes(count: int, most: int) -> int:
    """How many 🟦 a place gets: one per game, scaled down to BOX_WIDTH when the
    most common place has more games (a place with any games keeps at least one)."""
    if most <= BOX_WIDTH:
        return count
    return max(1, round(count / most * BOX_WIDTH)) if count else 0


def spread_chart(t: rules.Totals) -> str:
    """Every place, 1st to 8th, as a row of boxes: 🟦 a game, ⬛ the rest of the
    row, then the count. The game box is blue, not white: a white box reads as
    empty in Discord's light theme and the chart looks upside down."""
    counts = t.spread()
    width = min(max(counts), BOX_WIDTH)
    rows = []
    for place, count in enumerate(counts, start=1):
        filled = boxes(count, max(counts))
        row = "🟦" * filled + "⬛" * (width - filled)
        rows.append(f"`{ordinal(place)}` {row} **{count}**")
    return "\n".join(rows)


def recent(places: tuple[int, ...]) -> str:
    """Places newest first, five to a line: '🥇 1st · 🟥 6th · ...'."""
    shown = [f"{place_icon(p)} {ordinal(p)}" for p in places]
    return "\n".join(
        " · ".join(shown[i : i + RECENT_PER_LINE])
        for i in range(0, len(shown), RECENT_PER_LINE)
    )


def item_list(items, names: dict[str, str]) -> str:
    return ", ".join(
        rules.named(names, i) + (f" ×{n}" if n > 1 else "") for i, n in items
    )


def _player(report: TftReport) -> str:
    return player(report.name, report.tag)


def comps_embed(report: TftReport, found: list[rules.CompStats]) -> discord.Embed:
    lines = [
        f"**{rules.comp_label(c.key, report.names)}**\n└ {summary(c.totals)}"
        for c in found[:COMPS_SHOWN]
    ]
    more = len(found) - COMPS_SHOWN
    if more > 0:
        lines.append(f"-# …and {more} more in the menu")
    return make(
        f"🧩 {_player(report)} • Comps",
        description=clip("\n".join(lines) or "No games.", 4096),
        color=Color.INFO,
        footer="A comp is its two biggest traits • pick one for its units and games",
    )


def comp_embed(report: TftReport, stats: rules.CompStats) -> discord.Embed:
    names, t = report.names, stats.totals
    embed = make(
        f"🧩 {rules.comp_label(stats.key, names)}",
        description=summary(t),
        color=Color.INFO,
        footer=f"{_player(report)} • core units are on the board in half the games "
        "or more",
    )
    embed.add_field(name="📊 Every place", value=spread_chart(t), inline=False)
    core = []
    for u in stats.core():
        line = f"**{rules.named(names, u.unit)}** in {u.totals.games} of {t.games}"
        if u.items:
            line += f"\n-# {item_list(u.items, names)}"
        core.append(line)
    embed.add_field(
        name="🛡️ Core units",
        value=clip("\n".join(core) or "No unit in half the games.", 1024),
        inline=False,
    )
    shown = []
    for game in stats.games[:GAMES_SHOWN]:
        me = report.me(game)
        when = from_db_time(game["started_at"])
        shown.append(
            f"{place_icon(me['place'])} **{ordinal(me['place'])}**{SEP}"
            f"{rules.comp(me, names)}{SEP}Level {me['level']}{SEP}{relative(when)}"
        )
    embed.add_field(
        name=f"📅 Games (newest first{', last 10' if t.games > GAMES_SHOWN else ''})",
        value=clip("\n".join(shown), 1024),
        inline=False,
    )
    return embed


def comp_option(stats: rules.CompStats, names: dict[str, str]) -> tuple[str, str]:
    """(label, description) for the Comps menu."""
    t = stats.totals
    label = rules.comp_label(stats.key, names)
    about = summary(t, bold=False)
    return label[:100], about[:100]


def units_embed(report: TftReport, found: list[rules.UnitStats]) -> discord.Embed:
    names = report.names
    lines = []
    for u in found[:UNITS_SHOWN]:
        line = f"**{rules.named(names, u.unit)}**"
        if u.three_stars:
            line += f"  ⭐⭐⭐ ×{u.three_stars}"
        line += f"\n└ {summary(u.totals)}"
        if u.items:
            line += f"\n-# {item_list(u.items, names)}"
        lines.append(line)
    return make(
        f"🛡️ {_player(report)} • Units",
        description=clip("\n".join(lines) or "No games.", 4096),
        color=Color.INFO,
        footer=f"Most played first • places are the games the unit was on the board "
        f"• last {games(report.totals.games)}",
    )
