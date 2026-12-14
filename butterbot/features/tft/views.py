"""TFT embeds: the /tft stats Overview and Matches tabs, one game's board, and the
view with every tab (Comps and Units come from breakdowns.py)."""

from collections.abc import Awaitable, Callable

import discord

from butterbot.core.clock import from_db_time
from butterbot.core.embeds import Color, clip, make, relative
from butterbot.core.pagination import PaginatedView, page_buttons
from butterbot.core.replies import refuse
from butterbot.core.views import OwnedView
from butterbot.features.tft import breakdowns, rules
from butterbot.features.tft.breakdowns import place_icon
from butterbot.features.tft.service import TftReport

ICON = "🧩"
MATCHES_PER_PAGE = 8
LAST_N = 10
MIN_GAMES_FOR_BEST = 3
UNITS_ON_LINE = 3  # units on a match line
TIMEOUT = 300
# A board has 8 players; Discord allows 6,000 characters in one embed.
FIELD_SHOWN = 650
SUFFIX = {1: "st", 2: "nd", 3: "rd"}


def ordinal(n: int) -> str:
    """1st, 2nd, 3rd, 4th ... (places only go up to 8)."""
    return f"{n}{SUFFIX.get(n, 'th')}"


def player(name: str, tag: str) -> str:
    return f"{name}#{tag}"


def stars(tier: int) -> str:
    return "⭐" * max(1, min(tier, 4))


def _units(p: dict, names: dict[str, str], n: int | None = None, items=False) -> str:
    """Units by stars then cost: 'Jinx ⭐⭐⭐ (Infinity Edge) • Vi ⭐⭐'."""
    units = sorted(p["units"], key=lambda u: (-u[1], -u[3], u[0]))[:n]
    parts = []
    for uid, tier, held, _ in units:
        text = f"{rules.named(names, uid)} {stars(tier)}"
        if items and held:
            text += f" ({', '.join(rules.named(names, i) for i in held)})"
        parts.append(text)
    return " • ".join(parts) or "No units"


def _rank_line(report: TftReport) -> str:
    rank = report.rank
    if rank is None:
        return (
            "Unranked this set" if report.rank_known else "Rank unavailable right now"
        )
    return f"**{rank.label}** • {rank.lp} LP • {rank.games} ranked games this set"


def best_comp(report: TftReport) -> rules.CompStats | None:
    """The comp with the best average place among those played 3+ times."""
    enough = [
        c
        for c in rules.comps(report.games, report.puuid)
        if c.key and c.totals.games >= MIN_GAMES_FOR_BEST
    ]
    return min(enough, key=lambda c: (c.totals.average, -c.totals.games), default=None)


def _footer(report: TftReport) -> str:
    parts = [f"{rules.queue_label(report.queue)} • last {report.totals.games} games"]
    if report.missing:
        parts.append(f"{report.missing} older games not downloaded yet (API busy)")
    return " • ".join(parts)


def _decorate(embed: discord.Embed, report: TftReport) -> discord.Embed:
    embed.url = rules.tracker_link(report.name, report.tag, report.region)
    return embed


def overview_embed(report: TftReport) -> discord.Embed:
    t = report.totals
    embed = make(
        f"{ICON} {player(report.name, report.tag)}",
        description=_rank_line(report),
        color=Color.INFO,
        footer=_footer(report),
    )
    embed.add_field(
        name="🏆 Placements",
        value=f"Average **{t.average:.1f}** • Top 4 **{t.top_four_rate:.0f}%** "
        f"• 1st **{t.firsts}**",
        inline=False,
    )
    embed.add_field(
        name="📊 Every place",
        value=" • ".join(
            f"{place_icon(place)} {ordinal(place)} **{count}**"
            for place, count in enumerate(t.spread(), start=1)
        ),
        inline=False,
    )
    embed.add_field(
        name=f"📅 Last {min(LAST_N, t.games)} (newest first)",
        value=" ".join(f"{place_icon(p)}{p}" for p in t.placements[:LAST_N]),
        inline=False,
    )
    if best := best_comp(report):
        embed.add_field(
            name="⭐ Best comp",
            value=f"**{rules.comp_label(best.key, report.names)}** • average "
            f"**{best.totals.average:.1f}** in {best.totals.games} games",
            inline=False,
        )
    return _decorate(embed, report)


def _match_line(game: dict, report: TftReport) -> str:
    me = report.me(game)
    if me is None:
        return ""
    when = from_db_time(game["started_at"])
    return (
        f"{place_icon(me['place'])} **{ordinal(me['place'])}** • "
        f"{rules.comp(me, report.names) or 'No traits'} • level {me['level']} "
        f"• {relative(when)}\n"
        f"└ {_units(me, report.names, UNITS_ON_LINE)}"
    )


def match_pages(report: TftReport) -> list[discord.Embed]:
    games = report.games
    total = max(1, -(-len(games) // MATCHES_PER_PAGE))
    pages = []
    for i in range(total):
        chunk = games[i * MATCHES_PER_PAGE : (i + 1) * MATCHES_PER_PAGE]
        embed = make(
            f"📜 {player(report.name, report.tag)} • Matches",
            description=clip(
                "\n".join(_match_line(g, report) for g in chunk) or "No games.", 4096
            ),
            color=Color.INFO,
            footer=f"Page {i + 1}/{total} • {_footer(report)}",
        )
        pages.append(_decorate(embed, report))
    return pages


def board_embed(game: dict, puuid: str | None, names: dict[str, str]) -> discord.Embed:
    """One game: all 8 players by place, with traits, units and augments."""
    minutes = game.get("length", 0) // 60
    embed = make(
        f"🎮 {rules.queue_name(game.get('queue'))} • {minutes} min",
        color=Color.INFO,
        footer="➤ = the player looked up • ⭐ = unit stars",
    )
    if when := from_db_time(game.get("started_at")):
        embed.timestamp = when
    for p in game["players"]:
        who = player(p["name"], p["tag"]) if p["name"] else "Unknown player"
        mark = "➤ " if p["puuid"] == puuid else ""
        lines = [
            f"🧩 {rules.comp(p, names, 3) or 'No traits'}",
            _units(p, names, items=True),
        ]
        if p["augments"]:
            augments = ", ".join(rules.named(names, a) for a in p["augments"])
            lines.append(f"-# Augments: {augments}")
        embed.add_field(
            name=f"{place_icon(p['place'])} {mark}{ordinal(p['place'])} • {who} "
            f"• level {p['level']}",
            value=clip("\n".join(lines), FIELD_SHOWN),
            inline=False,
        )
    return embed


def _match_option(game: dict, report: TftReport) -> tuple[str, str]:
    me = report.me(game) or {"place": 0, "level": 0, "traits": [], "units": []}
    label = f"{place_icon(me['place'])} {ordinal(me['place'])} • " + (
        rules.comp(me, report.names) or "No traits"
    )
    return label[:100], f"Level {me['level']} • {_units(me, report.names, 3)}"[:100]


class TftStatsView(OwnedView):
    """Overview, Comps, Units and Matches tabs on one /tft stats message. Comps can
    open any comp's page and Matches any listed game's board."""

    def __init__(
        self,
        report: TftReport,
        owner_id: int | None,
        load_game: Callable[[str], Awaitable[dict | None]] | None = None,
    ) -> None:
        super().__init__(
            owner_id, hint="Run `/tft stats` to look for yourself.", timeout=TIMEOUT
        )
        self.report = report
        self.load_game = load_game
        self.message: discord.Message | None = None
        self.tab = "overview"
        self.page = 0
        self.picked: str | None = None  # the game open on Matches, or comp on Comps
        self.board: discord.Embed | None = None
        self.pages = match_pages(report)
        self.comps = rules.comps(report.games, report.puuid)
        self._build()

    def embed(self) -> discord.Embed:
        if self.tab == "comps":
            if self.picked and (stats := self._comp(self.picked)):
                return breakdowns.comp_embed(self.report, stats)
            return breakdowns.comps_embed(self.report, self.comps)
        if self.tab == "units":
            return breakdowns.units_embed(self.report)
        if self.tab == "matches":
            if self.picked and self.board:
                return self.board
            return self.pages[self.page]
        return overview_embed(self.report)

    def _tab_button(self, label: str, emoji: str, tab: str) -> discord.ui.Button:
        button = discord.ui.Button(
            label=label,
            emoji=emoji,
            style=discord.ButtonStyle.primary
            if self.tab == tab
            else discord.ButtonStyle.secondary,
            disabled=self.tab == tab and not self.picked,  # a game: back to the list
            row=0,
        )

        async def show(interaction: discord.Interaction) -> None:
            if tab != self.tab:
                self.tab, self.page = tab, 0
            self.picked = None
            await self._redraw(interaction)

        button.callback = show
        return button

    def _build(self) -> None:
        self.clear_items()
        self.add_item(self._tab_button("Overview", ICON, "overview"))
        self.add_item(self._tab_button("Comps", "🧬", "comps"))
        self.add_item(self._tab_button("Units", "🛡️", "units"))
        self.add_item(self._tab_button("Matches", "📜", "matches"))
        self.add_item(
            discord.ui.Button(
                label="tactics.tools",
                url=rules.tracker_link(
                    self.report.name, self.report.tag, self.report.region
                ),
                row=0,
            )
        )
        if self.tab == "comps" and self.comps:
            self.add_item(self._comp_picker())
        if self.tab != "matches":
            return
        if len(self.pages) > 1:
            for button in page_buttons(self.page, len(self.pages), self._turn, row=1):
                self.add_item(button)
        if self.load_game and self._page_games():
            self.add_item(self._game_picker())

    def _page_games(self) -> list[dict]:
        start = self.page * MATCHES_PER_PAGE
        return self.report.games[start : start + MATCHES_PER_PAGE]

    def _game_picker(self) -> discord.ui.Select:
        options = []
        for game in self._page_games():
            label, about = _match_option(game, self.report)
            options.append(
                discord.SelectOption(
                    label=label,
                    description=about,
                    value=game["id"],
                    default=game["id"] == self.picked,
                )
            )
        select = discord.ui.Select(
            placeholder="Pick a game for its board…", options=options, row=2
        )

        async def pick(interaction: discord.Interaction) -> None:
            match_id = select.values[0]
            game = await self.load_game(match_id)
            if not game:
                await refuse(
                    interaction,
                    "That game isn't saved, so it has no board. "
                    "Run `/tft stats` again to download it.",
                )
                return
            self.board = board_embed(game, self.report.puuid, self.report.names)
            self.picked = match_id
            await self._redraw(interaction)

        select.callback = pick
        return select

    def _comp(self, value: str) -> rules.CompStats | None:
        return next((c for c in self.comps if _comp_value(c) == value), None)

    def _comp_picker(self) -> discord.ui.Select:
        options = []
        for stats in self.comps[: breakdowns.COMPS_PICKED]:
            label, about = breakdowns.comp_option(stats, self.report.names)
            value = _comp_value(stats)
            options.append(
                discord.SelectOption(
                    label=label,
                    description=about,
                    value=value,
                    default=value == self.picked,
                )
            )
        select = discord.ui.Select(
            placeholder="Pick a comp for its units and games…", options=options, row=1
        )

        async def pick(interaction: discord.Interaction) -> None:
            self.picked = select.values[0]
            await self._redraw(interaction)

        select.callback = pick
        return select

    async def _turn(self, interaction: discord.Interaction, page: int) -> None:
        self.page, self.picked = page, None
        await self._redraw(interaction)

    async def _redraw(self, interaction: discord.Interaction) -> None:
        self._build()
        await interaction.response.edit_message(embed=self.embed(), view=self)


def _comp_value(stats: rules.CompStats) -> str:
    """A comp's menu value (trait ids; 100 characters at most)."""
    return ("|".join(stats.key) or "-")[:100]


# ---------------- Leaderboard ----------------

BOARD_PER_PAGE = 10
MEDALS = ("🥇", "🥈", "🥉")


class LeaderboardView(PaginatedView):
    """The TFT leaderboard in pages of 10. With no interaction (the daily post)
    anyone can turn pages."""

    def __init__(self, players: list[dict], interaction=None, timeout: float = 300):
        super().__init__(
            players,
            interaction,
            entries_per_page=BOARD_PER_PAGE,
            timeout=timeout,
            owner_hint="Run `/tft leaderboard` to get your own.",
        )

    def generate_embed(self) -> discord.Embed:
        start = self.page * BOARD_PER_PAGE
        lines = []
        for i, p in enumerate(self.data[start : start + BOARD_PER_PAGE], start + 1):
            medal = MEDALS[i - 1] if i <= len(MEDALS) else f"`{i:>2}.`"
            line = f"{medal} **{player(p['name'], p['tag'])}** • {p['rank']} • {p['lp']} LP"
            if when := from_db_time(p.get("updated_at")):
                line += f" • {relative(when)}"
            lines.append(line)
        return make(
            f"{ICON} TFT Leaderboard",
            description="\n".join(lines)
            or "No ranked players yet. Use `/tft stats` to add one.",
            color=Color.INFO,
            footer=f"Page {self.page + 1}/{self.max_page + 1} • {len(self.data)} players "
            "• Ranked • ranks refresh every 6 hours",
        )
