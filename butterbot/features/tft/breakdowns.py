"""The /tft stats Comps and Units tabs, and one comp's page. Built from a
TftReport; views.TftStatsView shows them."""

import discord

from butterbot.core.clock import from_db_time
from butterbot.core.embeds import Color, Icon, clip, make, relative
from butterbot.features.tft import rules
from butterbot.features.tft.service import TftReport

COMPS_SHOWN = 10  # comps listed on the Comps tab (the menu offers up to 25)
COMPS_PICKED = 25  # Discord's limit for a menu
UNITS_SHOWN = 15
GAMES_SHOWN = 10  # a comp's games on its page


def place_icon(place: int) -> str:
    """🥇🥈🥉 for the top 3, 🟩 for 4th, 🟥 for 5th to 8th."""
    if 1 <= place <= len(Icon.MEDALS):
        return Icon.MEDALS[place - 1]
    return "🟩" if place == rules.TOP_FOUR else "🟥"


def player(name: str, tag: str) -> str:
    return f"{name}#{tag}"


def games(n: int) -> str:
    return f"{n} game" if n == 1 else f"{n} games"


def summary(t: rules.Totals) -> str:
    """'5 games • avg **3.2** • top 4 80% • 1st 1'."""
    return (
        f"{games(t.games)} • avg **{t.average:.1f}** • top 4 {t.top_four_rate:.0f}% "
        f"• 1st {t.firsts}"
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
    embed.add_field(
        name="📊 Every place",
        value=" • ".join(
            f"{place_icon(place)} {place} **{count}**"
            for place, count in enumerate(t.spread(), start=1)
            if count
        ),
        inline=False,
    )
    core = []
    for u in stats.core():
        line = f"**{rules.named(names, u.unit)}** in {u.totals.games}/{t.games}"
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
            f"{place_icon(me['place'])} {me['place']} • "
            f"{rules.comp(me, names)} • level {me['level']} • {relative(when)}"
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
    about = f"{games(t.games)} • avg {t.average:.1f} • top 4 {t.top_four_rate:.0f}%"
    return label[:100], about[:100]


def units_embed(report: TftReport, found: list[rules.UnitStats]) -> discord.Embed:
    names = report.names
    lines = []
    for u in found[:UNITS_SHOWN]:
        line = f"**{rules.named(names, u.unit)}** • {summary(u.totals)}"
        if u.three_stars:
            line += f" • ⭐⭐⭐ ×{u.three_stars}"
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
