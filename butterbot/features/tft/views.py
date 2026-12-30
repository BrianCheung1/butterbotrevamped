"""TFT screens: the /tft stats Overview and Matches pages, one game's board, and the
V2 screen with every tab (Comps and Units come from breakdowns.py)."""

from collections.abc import Awaitable, Callable
from functools import partial

import discord

from butterbot.core import embeds, layout
from butterbot.core.app_emojis import labelled
from butterbot.core.clock import from_db_time
from butterbot.core.embeds import Color, full, relative
from butterbot.core.layout import OwnedLayout
from butterbot.core.pagination import page_buttons
from butterbot.core.replies import refuse
from butterbot.core.views import COPY_TIMEOUT, UNTIL_RESTART, tab_button
from butterbot.features.tft import breakdowns, icons, rules
from butterbot.features.tft.breakdowns import (
    SEP,
    games,
    ordinal,
    place_icon,
    player,
    recent,
    spread_chart,
)
from butterbot.features.tft.service import TftReport

ICON = "🧩"
MATCHES_PER_PAGE = 8
LAST_N = 10
UNITS_ON_LINE = 3  # units on a match line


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
    label = labelled(icons.rank(rank.label), embeds.pill(rank.label))
    return (
        f"{label} {embeds.pill(f'{rank.lp} LP')} • {rank.games} ranked games this set"
    )


def _footer(report: TftReport) -> str:
    parts = [f"{rules.queue_label(report.queue)} · last {games(report.totals.games)}"]
    if report.missing:
        parts.append(f"{report.missing} older games not downloaded yet (API busy)")
    return " · ".join(parts)


def _about(name: str, t: rules.Totals) -> str:
    """ "**Jinx** • 27 games • avg 4.0 • 56% top 4", like /valorant stats."""
    avg = f"{t.average:.1f}" if t.average else "–"
    return f"**{name}** • {games(t.games)} • avg {avg} • {t.top_four_rate:.0f}% top 4"


def overview_page(
    report: TftReport,
    comps: list[rules.CompStats],
    units: list[rules.UnitStats] | None = None,
) -> layout.Page:
    t = report.totals
    page = layout.Page(
        f"Overview • {rules.queue_label(report.queue)}",
        ICON,
        _rank_line(report),
        footnote=_footer(report),
    )
    if not t.games:
        return page
    page.body = [
        layout.block("📈 Numbers", breakdowns.numbers(t)),
        layout.block(
            f"📅 Last {min(LAST_N, t.games)} (newest first)",
            recent(t.placements[:LAST_N]),
        ),
        layout.block("📊 Every place", spread_chart(t)),
    ]
    most = []
    if comps:
        most.append(
            f"Comp {_about(rules.comp_label(comps[0].key, report.names), comps[0].totals)}"
        )
    if units:
        most.append(
            f"Unit {_about(rules.named(report.names, units[0].unit), units[0].totals)}"
        )
    if best := rules.best_comp(comps):
        most.append(
            "⭐ Best " + _about(rules.comp_label(best.key, report.names), best.totals)
        )
    if most:
        page.body += [layout.divider(), layout.block("🔁 Most played", "\n".join(most))]
    return page


def match_pages(report: TftReport) -> list[layout.Page]:
    games = report.games
    total = max(1, -(-len(games) // MATCHES_PER_PAGE))
    pages = []
    for i in range(total):
        chunk = games[i * MATCHES_PER_PAGE : (i + 1) * MATCHES_PER_PAGE]
        page = layout.Page(
            "Matches",
            "📜",
            "Newest first • pick a game below for its board" if chunk else "No games.",
            footnote=f"Page {i + 1}/{total} · {_footer(report)}",
        )
        if chunk:
            page.body = [layout.text(breakdowns.game_rows(chunk, report))]
        pages.append(page)
    return pages


def board_card(game: dict, puuid: str | None, names: dict[str, str]):
    """One game as a card: how it went, then all 8 players by place with
    their traits and units (with items), the player looked up marked ➤. The
    card is green for a top 4 finish, red below it."""
    minutes = game.get("length", 0) // 60
    me = rules.player_in(game, puuid) if puuid else None
    head = f"## 🎮 {rules.queue_name(game.get('queue'))} • {minutes} min"
    color = Color.INFO
    if me:
        head += f"\n{place_icon(me['place'])} **{ordinal(me['place'])} place**"
        color = Color.SUCCESS if me["place"] <= rules.TOP_FOUR else Color.FAILURE
    if when := from_db_time(game.get("started_at")):
        head += f"\n-# Played {full(when)}"
    key = layout.small("➤ = the player looked up • ⭐ = unit stars")
    players = []
    for p in game["players"]:
        who = player(p["name"], p["tag"]) if p["name"] else "Unknown player"
        mark = "➤ " if p["puuid"] == puuid else ""
        players.append(
            f"{place_icon(p['place'])} **{mark}{ordinal(p['place'])}{SEP}{who}**"
            f"{SEP}Level {p['level']}\n"
            f"🧩 {rules.comp(p, names, 3)}\n"
            f"-# {_units(p, names, items=True)}"
        )
    # Only the longest players are cut, and only if the board needs it.
    players = layout.fit(players, layout.MAX_TEXT - len(head) - len(key.content))
    return layout.card(
        layout.text(head),
        layout.divider(),
        *map(layout.text, players),
        key,
        color=color,
    )


def _match_option(game: dict, report: TftReport) -> tuple[str, str]:
    me = report.me(game) or {"place": 0, "level": 0, "traits": [], "units": []}
    label = f"{place_icon(me['place'])} {ordinal(me['place'])} • " + rules.comp(
        me, report.names
    )
    return label[:100], f"Level {me['level']}{SEP}{_units(me, report.names, 3)}"[:100]


class TftStatsScreen(OwnedLayout):
    """Overview, Comps, Units, Matches and Last game on one /tft stats message
    (V2): each page is a card with its buttons under it. Comps can open any
    comp's page and Matches any listed game's board.

    `load_game` reads one saved game by id; `refresh(screen, interaction)`
    looks the player up again (the Refresh button)."""

    def __init__(
        self,
        report: TftReport,
        owner_id: int | None,
        load_game: Callable[[str], Awaitable[dict | None]] | None = None,
        refresh: Callable[["TftStatsScreen", discord.Interaction], Awaitable[None]]
        | None = None,
        timeout: float | None = UNTIL_RESTART,
    ) -> None:
        super().__init__(
            owner_id,
            hint="Run `/tft stats` to look for yourself.",
            timeout=timeout,
        )
        self.load_game = load_game
        self.refresh = refresh
        self.tab = "overview"
        self.page = 0
        self.picked: str | None = None  # the game open on Matches, or comp on Comps
        self.game: dict | None = None  # the game picked on Matches
        self.update_report(report)

    @property
    def key(self) -> tuple[str, str, str, str]:
        """Who this screen shows, for the shared Refresh cooldown."""
        r = self.report
        return ("tft", r.name.lower(), r.tag.lower(), r.region)

    async def open_copy(self, interaction, pressed) -> bool:
        """Someone else's click: their own private copy of these stats (the
        same games, nothing looked up again), on the tab they pressed."""
        copy = TftStatsScreen(
            self.report,
            interaction.user.id,
            load_game=self.load_game,
            refresh=self.refresh,
            timeout=COPY_TIMEOUT,
        )
        copy.tab, copy.page = self.tab, self.page
        # A game's board: the copy opens on that tab's list.
        if tab := getattr(pressed, "tab_key", None):
            copy.tab, copy.page = tab, 0
        elif self.tab == "comps":
            values = (interaction.data or {}).get("values")
            comp = isinstance(pressed, discord.ui.Select) and values
            copy.picked = values[0] if comp else self.picked  # its place in comps
        await copy.open(interaction, ephemeral=True)
        return True

    def update_report(self, report: TftReport) -> None:
        """New games and rank (a Refresh); keeps the tab, closes a comp or
        game that was open (its place in the lists may have moved)."""
        self.report = report
        self.pages = match_pages(report)
        self.comps = rules.comps(report.games, report.puuid)
        self.units: list[rules.UnitStats] | None = None  # worked out on first view
        self.page = min(self.page, len(self.pages) - 1)
        self.picked = self.game = None

    def current(self) -> layout.Page:
        """The open tab's page, unless it's a board (open_board)."""
        if self.tab == "comps":
            if self.picked:
                return breakdowns.comp_page(self.report, self.comps[int(self.picked)])
            return breakdowns.comps_page(self.report, self.comps)
        if self.tab == "units":
            if self.units is None:
                self.units = rules.units(self.report.games, self.report.puuid)
            return breakdowns.units_page(self.report, self.units)
        if self.tab == "matches":
            return self.pages[self.page]
        if self.units is None:
            self.units = rules.units(self.report.games, self.report.puuid)
        return overview_page(self.report, self.comps, self.units)

    def open_board(self) -> discord.ui.Container | None:
        """A game's board when the open tab shows one: Last game, or a game
        picked on Matches."""
        if self.tab == "matches" and self.game:
            return board_card(self.game, self.report.puuid, self.report.names)
        if self.tab == "last" and self.report.games:
            r = self.report
            return board_card(r.games[0], r.puuid, r.names)
        return None

    def draw(self) -> None:
        card = self.open_board()
        if card is None:
            subject = player(self.report.name, self.report.tag)
            card = layout.card(*layout.page_items(subject, self.current()))
        for menu in self._menus():  # it changes what the card shows: inside it
            card.add_item(menu)
        for item in [card, *self._controls()]:  # the buttons under the card
            self.add_item(item)

    def _controls(self) -> list[discord.ui.Item]:
        """The rows under the card: tabs, then Last game, Refresh and the
        link, then page buttons on Matches."""
        tabs = [
            self._tab("Overview", ICON, "overview"),
            self._tab("Comps", "🧬", "comps"),
            self._tab("Units", "🛡️", "units"),
            self._tab("Matches", "📜", "matches"),
        ]
        second = [self._tab("Last game", "🎮", "last")] if self.report.games else []
        if self.refresh is not None:
            second.append(
                layout.button("Refresh", partial(self.refresh, self), emoji="🔄")
            )
        r = self.report
        second.append(
            discord.ui.Button(
                label="tactics.tools", url=rules.tracker_link(r.name, r.tag, r.region)
            )
        )
        rows = [layout.row(*tabs), layout.row(*second)]
        if self.tab == "matches" and len(self.pages) > 1 and not self.picked:
            rows.append(
                layout.row(*page_buttons(self.page, len(self.pages), self._turn))
            )
        return rows

    def _menus(self) -> list[discord.ui.ActionRow]:
        """The open tab's menu: a comp on Comps, a game on Matches."""
        if self.tab == "comps" and self.comps:
            return [layout.row(self._comp_picker())]
        if self.tab == "matches" and self.load_game and self._page_games():
            return [layout.row(self._game_picker())]
        return []

    def _tab(self, label: str, emoji: str, tab: str) -> discord.ui.Button:
        async def show(interaction: discord.Interaction) -> None:
            if tab != self.tab:
                self.tab, self.page = tab, 0
            self.picked = self.game = None  # back to the list (same page)
            await self.show(interaction)

        # On a game or a comp, its tab button goes back to the list.
        return tab_button(
            label, emoji, self.tab == tab, show, reopen=bool(self.picked), key=tab
        )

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
            placeholder="Pick a game for its board…", options=options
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
            self.game, self.picked = game, match_id
            await self.show(interaction)

        select.callback = pick
        return select

    def _comp_picker(self) -> discord.ui.Select:
        options = []
        for i, stats in enumerate(self.comps[: breakdowns.COMPS_PICKED]):
            label, about = breakdowns.comp_option(stats, self.report.names)
            value = str(i)  # its place in self.comps
            options.append(
                discord.SelectOption(
                    label=label,
                    description=about,
                    value=value,
                    default=value == self.picked,
                )
            )
        select = discord.ui.Select(
            placeholder="Pick a comp for its units and games…", options=options
        )

        async def pick(interaction: discord.Interaction) -> None:
            self.picked = select.values[0]
            await self.show(interaction)

        select.callback = pick
        return select

    async def _turn(self, interaction: discord.Interaction, page: int) -> None:
        self.page = page  # page buttons only show with no game open
        await self.show(interaction)


# ---------------- Leaderboard ----------------

BOARD_PER_PAGE = 10
BOARD_KEY = "tft_board"  # its lasting pages (the daily post)
BOARD_TITLE = f"{ICON} TFT Leaderboard"
BOARD_EMPTY = "No ranked players yet. Use `/tft stats` to add one."


def board_lines(players: list[dict], start: int) -> str:
    """One short line per player (no update time: it would wrap on phones),
    numbered from `start` (0-based)."""
    if not players:
        return BOARD_EMPTY
    return embeds.board_rows(
        [
            (p.get("place", i), player(p["name"], p["tag"]), p["rank"], str(p["lp"]))
            for i, p in enumerate(players, start + 1)
        ],
        [icons.rank(p["rank"]) for p in players],
        "LP",
    )


def updated(players: list[dict]):
    """When the board's newest rank was saved (None for an empty board)."""
    return layout.newest(from_db_time(p.get("updated_at")) for p in players)


def board_items(rows: list[dict], start: int) -> list[discord.ui.Item]:
    return [layout.heading(BOARD_TITLE), layout.text(board_lines(rows, start))]


def board_post(players: list[dict], page: int) -> layout.Post:
    """A page of the nightly post: anyone can page through it, for good."""
    return layout.lasting_list(
        BOARD_KEY,
        players,
        BOARD_PER_PAGE,
        board_items,
        page,
        embeds.plural(len(players), "player"),
        layout.ranks_updated(updated(players)),
    )


def placement_card(entry: dict, place: int, total: int) -> layout.Still:
    """One player's place on the board (/tft leaderboard name tag)."""
    name, tag = entry["name"], entry["tag"]
    items = [
        layout.heading(f"{ICON} {player(name, tag)}"),
        layout.text(
            f"**#{place}** of {embeds.plural(total, 'player')}\n"
            f"{labelled(icons.rank(entry['rank']), f'**{entry["rank"]}**')} • "
            f"{entry['lp']} LP"
        ),
    ]
    if moment := from_db_time(entry.get("updated_at")):
        items.append(layout.small(f"Rank updated {relative(moment)}"))
    link = discord.ui.Button(
        label="tactics.tools",
        url=rules.tracker_link(name, tag, entry.get("region") or "na"),
    )
    return layout.Still(layout.card(*items, layout.row(link)))


LIST_KEY = "tft_list"  # /tft leaderboard's lasting pages (decision 0015)


def leaderboard_post(players: list[dict], owner: int, page: int) -> layout.Post:
    """/tft leaderboard in pages of 10, for the person who asked: lasting, so
    its pages still turn after a restart, drawn from the board as it is then."""
    return layout.owned_list(
        LIST_KEY,
        owner,
        players,
        BOARD_PER_PAGE,
        board_items,
        page,
        embeds.plural(len(players), "player"),
        layout.ranks_updated(updated(players)),
    )
