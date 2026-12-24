"""The /tft stats Comps and Units tabs, and one comp's page. Built from a
TftReport; views.TftStatsScreen shows them."""

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color, Icon, clip, make
from butterbot.features.tft import rules
from butterbot.features.tft.service import TftReport

COMPS_SHOWN = 10  # comps listed on the Comps tab (the menu offers up to 25)
COMPS_PICKED = 25  # Discord's limit for a menu
UNITS_SHOWN = 15
GAMES_SHOWN = 10  # a comp's games on its page
SEP = " │ "  # between stats; "•" stays between trait names
BOX_WIDTH = 10  # most boxes on a row of the "Every place" chart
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
    """How long a place's bar is: one per game, scaled down to BOX_WIDTH when
    the most common place has more games (a place with any games keeps one)."""
    if most <= BOX_WIDTH:
        return count
    return max(1, round(count / most * BOX_WIDTH)) if count else 0


def spread_chart(t: rules.Totals) -> str:
    """Every place, 1st to 8th, as a bar and its count in a table: top 4 in
    green, the rest red (the place says the same)."""
    counts = t.spread()
    width = min(max(counts), BOX_WIDTH)
    rows = []
    for place, count in enumerate(counts, start=1):
        filled = boxes(count, max(counts))
        bar = embeds.FILLED * filled + embeds.EMPTY * (width - filled)
        rows.append([ordinal(place), bar, str(count)])
    colors = ["green" if place <= rules.TOP_FOUR else "red" for place in range(1, 9)]
    return embeds.table(rows, right={2}, colors=colors)


def recent(places: tuple[int, ...]) -> str:
    """Places newest first, each in a box: `2` `5` `1` ..."""
    return " ".join(embeds.pill(str(p)) for p in places)


def numbers(t: rules.Totals) -> str:
    """Average place, top 4 and wins in a table."""
    win = t.firsts / t.games * 100 if t.games else 0
    return embeds.table(
        [
            [
                "Avg place",
                f"{t.average:.1f}" if t.average else "–",
                "Top 4",
                f"{t.top_four_rate:.0f}%",
            ],
            ["Wins", str(t.firsts), "Win %", f"{win:.0f}%"],
            ["Games", str(t.games)],
        ]
    )


def pills(t: rules.Totals) -> str:
    """ "`12 games` `Avg 3.2` `Top 4 75%` `Wins 2`" for a comp or unit."""
    avg = f"{t.average:.1f}" if t.average else "–"
    return " ".join(
        embeds.pill(text)
        for text in (
            games(t.games),
            f"Avg {avg}",
            f"Top 4 {t.top_four_rate:.0f}%",
            f"Wins {t.firsts}",
        )
    )


TRAIT_WIDTH = 14  # a game's top trait cut to this in a Matches row


def game_rows(found: list[dict], report: TftReport) -> str:
    """Games as rows: the place's medal or square in front, then the place,
    the top trait and the level, lined up (the full board is in the menu)."""
    rows, faces = [["Place", "Top trait", "Lv"]], ["🏁"]
    for game in found:
        if (me := report.me(game)) is None:
            continue
        rows.append(
            [
                ordinal(me["place"]),
                clip(rules.comp(me, report.names, 1), TRAIT_WIDTH),
                str(me["level"]),
            ]
        )
        faces.append(place_icon(me["place"]))
    return embeds.icon_rows(rows, faces, right={2}) if len(rows) > 1 else "No games."


def item_list(items, names: dict[str, str]) -> str:
    return ", ".join(
        rules.named(names, i) + (f" ×{n}" if n > 1 else "") for i, n in items
    )


def _player(report: TftReport) -> str:
    return player(report.name, report.tag)


def comps_embed(report: TftReport, found: list[rules.CompStats]) -> discord.Embed:
    lines = [
        f"**{rules.comp_label(c.key, report.names)}**\n{pills(c.totals)}"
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
        description=numbers(t),
        color=Color.INFO,
        footer=f"{_player(report)} • core units are on the board in half the games "
        "or more",
    )
    embed.add_field(name="📊 Every place", value=spread_chart(t), inline=False)
    core = []
    for u in stats.core():
        line = f"**{rules.named(names, u.unit)}** {embeds.pill(f'{u.totals.games} of {t.games}')}"
        if u.items:
            line += f"\n-# {item_list(u.items, names)}"
        core.append(line)
    embed.add_field(
        name="🛡️ Core units",
        value=clip("\n".join(core) or "No unit in half the games.", 1024),
        inline=False,
    )
    embed.add_field(
        name=f"📅 Games (newest first{', last 10' if t.games > GAMES_SHOWN else ''})",
        value=game_rows(list(stats.games[:GAMES_SHOWN]), report),
        inline=False,
    )
    return embed


def comp_option(stats: rules.CompStats, names: dict[str, str]) -> tuple[str, str]:
    """(label, description) for the Comps menu."""
    t = stats.totals
    label = rules.comp_label(stats.key, names)
    about = summary(t, bold=False)
    return label[:100], about[:100]


UNIT_WIDTH = 11  # unit names cut to this in the Units table
ITEM_UNITS = 5  # units whose items are listed under the table


def units_embed(report: TftReport, found: list[rules.UnitStats]) -> discord.Embed:
    names = report.names
    shown = found[:UNITS_SHOWN]
    embed = make(
        f"🛡️ {_player(report)} • Units",
        description=None if shown else "No games.",
        color=Color.INFO,
        footer=f"Most played first • places are the games the unit was on the board "
        f"• 3★ = times it reached 3 stars • last {games(report.totals.games)}",
    )
    if not shown:
        return embed
    rows = [["Unit", "Games", "Avg", "Top 4", "3★"]] + [
        [
            clip(rules.named(names, u.unit), UNIT_WIDTH),
            str(u.totals.games),
            f"{u.totals.average:.1f}",
            f"{u.totals.top_four_rate:.0f}%",
            str(u.three_stars or "-"),
        ]
        for u in shown
    ]
    embed.add_field(
        name="📋 Every unit", value=embeds.table(rows, right={1, 2, 3, 4}), inline=False
    )
    items = [
        f"**{rules.named(names, u.unit)}** {item_list(u.items, names)}"
        for u in shown[:ITEM_UNITS]
        if u.items
    ]
    if items:
        embed.add_field(
            name="🧰 Most built items", value=clip("\n".join(items), 1024), inline=False
        )
    return embed
