"""Valorant screens: the /valorant stats and /valorant mmr screens (V2),
leaderboard, removals."""

import asyncio
from collections.abc import Awaitable, Callable
from copy import copy
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from io import BytesIO

import discord

from butterbot.core import embeds, lasting, layout
from butterbot.core.app_emojis import as_emoji, labelled
from butterbot.core.clock import utcnow
from butterbot.core.embeds import (
    Color,
    Icon,
    clip,
    make,
    progress_bar,
    relative,
)
from butterbot.core.layout import OwnedLayout
from butterbot.core.logger import setup_logger
from butterbot.core.pagination import clamp, page_buttons, page_count
from butterbot.core.replies import refuse
from butterbot.core.views import COPY_TIMEOUT, UNTIL_RESTART, tab_button
from butterbot.features.valorant import breakdowns, chart, icons, rules
from butterbot.features.valorant.service import (
    MIN_SHARE_GAMES,
    MMRReport,
    PiBoard,
    StatsReport,
)

logger = setup_logger("Valorant")

RED = discord.Color.from_rgb(220, 20, 60)
BLUE = discord.Color.from_rgb(65, 105, 225)
GREY = discord.Color.from_rgb(128, 128, 128)
RESULTS = ("win", "loss", "draw")
# A game's result everywhere (/valorant mmr, Matches): shapes, not only colours
RESULT_EMOJI = {"win": "✅", "loss": "❌", "draw": "➖", None: "➖"}
MATCHES_PER_PAGE = 8
# A scoreboard's parts, so the whole fits in V2's 4000 characters with room
# for its heading and key: two teams, then "Your game".
RANKS_LIMIT = 800  # the players' agents, ranks and openers under a team table
YOU_LIMIT = 1200
PER_PAGE = 10
# /valorant stats tabs built by breakdowns.py; Maps and Agents can open one.
BREAKDOWN_TABS = {
    "maps": breakdowns.maps_page,
    "agents": breakdowns.agents_page,
    "weapons": breakdowns.weapons_page,
}
TAB_KIND = {"maps": "map", "agents": "agent"}
TAB_KEY = {"maps": rules.map_of, "agents": rules.agent_of}
PICK_OPTIONS = 25  # Discord's limit for a dropdown


def player(name: str, tag: str) -> str:
    return f"{name}#{tag}"


def _rank_line(rank: rules.Rank | None) -> str:
    """The rank, RR to the next one and shields; then the peak."""
    if rank is None:
        return ""
    name = labelled(icons.rank(rank.name), embeds.pill(rank.name))
    line = f"{name} {embeds.pill(f'{rank.rr} RR')}"
    if rank.games_needed:
        line += f" • {rank.games_needed} placement games left"
    elif rank.to_next is not None:
        line += f" ({rank.to_next} to rank up)"
    if rank.shields:
        line += f" • 🛡️ {rank.shields} shields"
    if rank.leaderboard:
        line += f" • #{rank.leaderboard:,} on the leaderboard"
    extras = []
    if rank.peak:
        extras.append(f"🏔️ Peak {rank.peak}")
    if extras:
        line += "\n-# " + " • ".join(extras)
    return line


OUTCOME_WORD = {"win": "Victory", "loss": "Defeat", "draw": "Draw"}


def form_line(matches: list[dict]) -> str:
    """The newest 10 matches' record: "**3W-7L**" (ten squares made the line
    wrap on a phone)."""
    form = rules.recent_form(matches)
    if not form:
        return ""
    return f"**{embeds.record(*(form.count(r) for r in ('win', 'loss', 'draw')))}**"


# ---------------- /valorant stats ----------------


def _rank_named(name: str | None) -> str:
    """A rank with its badge: "<:rank_19:…> Diamond 2"."""
    name = name or "Unranked"
    return labelled(icons.rank(name), name)


def _agent_named(stats: dict) -> str:
    """The agent with their face: "<:agent_jett:…> Jett"."""
    name = _agent(stats)
    return labelled(icons.agent(name), name)


def _agent(stats: dict) -> str:
    character = stats.get("character") or {}
    return (
        character.get("name", "Unknown")
        if isinstance(character, dict)
        else str(character)
    )


def _when(match: dict) -> str:
    started = (match.get("meta") or {}).get("started_at")
    if not started:
        return ""
    try:
        return " • " + relative(rules.parse_time(started))
    except ValueError:
        return ""


PI = "π"  # a game where the score was 3 kills, 14 deaths at some point
EXACT = "🎯"  # a π game that ended on 3 kills, 14 deaths


BLAZE = "🌿"  # a game where the score was 4 kills, 20 deaths at some point
GOOSE_EGG = "🥚"  # a game ended with 0 kills and 10+ deaths


@dataclass(frozen=True)
class ScoreLine:
    """A score the leaderboard counts games of (rounds.MARKS): its tab,
    heading, column and what it means."""

    mark: str  # rounds.MARKS key, and the tab's name
    label: str  # the tab and the players' line: "4/20s"
    icon: Callable[[], str]  # its emoji, "" until loaded
    fallback: str  # shown instead until then
    heading: str  # "Most 4/20s"
    column: str  # the count's column: "4/20s"
    meaning: str  # the small line under the board
    ended: str | None  # "4/20": games that ended on it get an Exact column
    nobody: str  # the board with nobody on it: "Nobody's hit 4/20"

    def emoji(self) -> str:
        return self.icon() or self.fallback


SCORE_LINES = [
    ScoreLine("pi", "Games pied", icons.pi, PI, "Most games pied", "Pied",
              "π game: your score hit 3 kills, 14 deaths • Exact: the game ended on it",
              "3/14", "Nobody's been pied"),
    ScoreLine("blaze", "4/20s", icons.blaze, BLAZE, "Most 4/20s", "4/20s",
              "4/20: your score hit 4 kills, 20 deaths • Exact: the game ended on it",
              "4/20", "Nobody's hit 4/20"),
    ScoreLine("zero", "Goose eggs", icons.goose_egg, GOOSE_EGG, "Most goose eggs",
              "Games", "Goose egg: you ended the game with 0 kills and 10+ deaths", None,
              "Nobody's ended a game on 0 kills"),
]  # fmt: skip
LINES = {line.mark: line for line in SCORE_LINES}


@dataclass(frozen=True)
class ShareLine:
    """A board ranked by share (rounds.SHARE_BOARDS): first bloods of
    rounds, match MVPs of games, headshots of shots..."""

    mark: str  # rounds.SHARE_BOARDS key: "fb", "mvp", "hs_low", ...
    label: str  # its menu option and the player's line: "First bloods"
    emoji: str
    column: str  # the count's column: "FB"
    meaning: str  # the small line under the board
    heading: str  # "Most first bloods"
    per: str = "rounds"  # what it's a share of: "rounds", "games" or "shots"
    lowest: bool = False  # lowest share first (a lookup shows its highest twin)


SHARE_LINES = [
    ShareLine("fb", "First bloods", "🩸", "FB", "First blood: the round's first kill",
              "Most first bloods"),
    ShareLine("fd", "First deaths", "💀", "FD", "First death: the round's first to die",
              "Most first deaths"),
    ShareLine("mvp", "Match MVP", "⭐", "MVP",
              "Match MVP: the top combat score of all 10 players",
              "Most often match MVP", "games"),
    ShareLine("bottom", "Bottom frag", "📉", "Bottom",
              "Bottom frag: the lowest combat score on their team",
              "Most often bottom frag", "games"),
    ShareLine("last", "Last in lobby", "🪦", "Last",
              "Last in lobby: the lowest combat score of all 10 players",
              "Most often last in the lobby", "games"),
    ShareLine("hs", "Headshot %", "🧠", "Head",
              "Headshot %: their hits that landed on the head",
              "Highest headshot %", "shots"),
    ShareLine("hs_low", "Lowest headshot %", "🧠", "Head",
              "Headshot %: their hits that landed on the head",
              "Lowest headshot %", "shots", lowest=True),
    ShareLine("body", "Body shot %", "👕", "Body",
              "Body shot %: their hits that landed on the body",
              "Highest body shot %", "shots"),
    ShareLine("body_low", "Lowest body shot %", "👕", "Body",
              "Body shot %: their hits that landed on the body",
              "Lowest body shot %", "shots", lowest=True),
]  # fmt: skip
SHARE = {line.mark: line for line in SHARE_LINES}


def pi_mark() -> str:
    return icons.pi() or f"**{PI}**"


def is_pi(stats: dict) -> bool:
    return bool((stats.get("log") or {}).get("pi"))


MAP_WIDTH = 7  # map names cut to this in the Matches rows, so they fit a phone
MATCH_HEADER = ["Map", "Score", "K/D/A", "ACS", "#"]
MATCH_ICONS = "🏁🧑‍🚀"  # over the result and agent columns


def _match_row(match: dict, report: StatsReport) -> tuple[list[str], str, str]:
    """One game on the Matches tab: its row (map, score, K/D/A, ACS, lobby
    place), the icons in front (✅/❌ and the agent's face) and π behind.
    HS and the full scoreboard are in the game menu."""
    meta = match.get("meta") or {}
    stats = match.get("stats") or {}
    o = rules.outcome(match)
    acs = round(rules.ratio(stats.get("score", 0), o.rounds))
    place = ""
    detail = report.details.get(meta.get("id"))
    if detail and report.puuid and (found := detail.placement(report.puuid)):
        place = f"#{found}"
    row = [
        clip((meta.get("map") or {}).get("name", "Unknown"), MAP_WIDTH),
        f"{o.team_score}-{o.enemy_score}",
        f"{stats.get('kills', 0)}/{stats.get('deaths', 0)}/{stats.get('assists', 0)}",
        str(acs),
        place,
    ]
    face = icons.agent(_agent(stats)) or embeds.MISSING_ICON
    return (
        row,
        RESULT_EMOJI.get(o.result, "➖") + face,
        pi_mark() if is_pi(stats) else "",
    )


def _match_rows(chunk: list[dict], report: StatsReport) -> str:
    rows = [_match_row(m, report) for m in chunk]
    return embeds.icon_rows(
        [MATCH_HEADER] + [r for r, _, _ in rows],
        [MATCH_ICONS] + [i for _, i, _ in rows],
        right={3},
        after=[""] + [a for _, _, a in rows],
    )


def _id(match: dict) -> str | None:
    return (match.get("meta") or {}).get("id")


def _match_option(match: dict) -> tuple[str, str]:
    """A game as a menu option: "✅ Ascent 13-5 • Jett" over "K/D/A 18/12/4 •
    ACS 260" (menus can't show Discord timestamps)."""
    stats = match.get("stats") or {}
    o = rules.outcome(match)
    acs = round(rules.ratio(stats.get("score", 0), o.rounds))
    map_name = ((match.get("meta") or {}).get("map") or {}).get("name", "Unknown")
    label = (
        f"{RESULT_EMOJI[o.result]} {map_name} {o.team_score}-{o.enemy_score} "
        f"• {_agent(stats)}"
    )
    kda = "/".join(str(stats.get(k, 0)) for k in ("kills", "deaths", "assists"))
    pi = f" • {PI}" if is_pi(stats) else ""
    return label[:100], f"K/D/A {kda} • ACS {acs}{pi}"


def _detail_note(report: StatsReport) -> str:
    if report.source == "saved":
        return "API busy: saved games only, the newest may be missing"
    if report.source == "stored":
        note = "API busy: HenrikDev's stored matches, some may be missing"
        if report.details_skipped:
            note += " • No first bloods or placements"
        elif len(report.details) < report.loaded:
            note += f" • First bloods from the latest {len(report.details)}"
        return note
    return ""


def period_phrase(period: str) -> str:
    """The period inside a sentence: "this act", "the last 7 days", "all
    stored matches"."""
    label = rules.period_label(period).lower()
    return label if label.startswith(("this", "all")) else f"the {label}"


def reading_list(period: str) -> str:
    """ "Reading the match list for this act…": says which games are being
    looked for while the list loads."""
    return f"Reading the match list for {period_phrase(period)}…"


def starting_embed(name: str, tag: str, period: str) -> discord.Embed:
    """Sent the moment the command runs, before anything is fetched."""
    return make(
        f"⏳ Loading {player(name, tag)}",
        description=reading_list(period),
        color=Color.INFO,
        url=rules.tracker_link(name, tag),
    )


def loading_page(report: StatsReport, loading: bool = True) -> layout.Page:
    """Shown until every game in the period is loaded: no partial totals."""
    if report.expected is None:
        bar, status = "", reading_list(report.period)
    else:
        up_to = "" if report.expected_exact else "up to "
        bar = (
            f"`{progress_bar(report.loaded, report.expected, 12)}` "
            f"**{report.loaded} / {up_to}{report.expected}** games\n"
        )
        status = (
            f"Loading the games for {period_phrase(report.period)}…"
            if report.expected_exact
            else "Loading older games until the start of the act is found…"
        )
    scope = breakdowns.scope(report)
    if loading:
        return layout.Page(
            f"Loading • {scope}",
            "⏳",
            headline=bar + status,
            footnote="Updates by itself; stats show once every game is in",
        )
    return layout.Page(
        f"Couldn't load every game • {scope}",
        "⚠️",
        headline=bar
        + "The Valorant API is busy, so some games couldn't be loaded. Run the "
        "command again in a minute; what's loaded so far is saved.",
    )


def _matches_line(report: StatsReport) -> str:
    return (
        f"**{embeds.plural(report.totals.matches, 'Competitive match', 'Competitive matches')}**"
        f"{_oldest_note(report)}"
    )


def stats_overview(report: StatsReport, loading: bool = False) -> layout.Page:
    t = report.totals
    headline = [
        line
        for line in (
            _old_act_note(report),
            _rank_line(report.rank),
            _matches_line(report),
        )
        if line
    ]
    # K/D/A is a game, ACS a round: the totals' sums mean little on their own
    body = [layout.block("📈 Numbers", breakdowns.numbers(t))]
    lines = []
    if t.log_games:  # replayed from round logs: games saved before them can't say
        pied, exact = t.log.get("pi", 0), t.log.get("pi_end", 0)
        # "Games pied • 6 • 1.9% chance to pi • 🎯 1 ended 3/14": of the games
        # with round logs, then when the newest one was
        lines.append(
            f"**{icons.pi() or PI} Games pied** • **{pied}** • "
            f"{100 * pied / t.log_games:.1f}% chance to pi"
            + (f" • {EXACT} **{exact}** ended 3/14" if exact else "")
            + _last_pi(report)
        )
        lines += _score_lines(t.log)
    lines.append(f"**📅 Last 10 games** {form_line(report.matches) or '–'}")
    if t.win_streak or t.loss_streak:  # its own line: both don't fit on a phone
        lines.append(
            f"**🔥 Longest streaks** **{t.win_streak}W** • 🧊 **{t.loss_streak}L**"
        )
    body.append(layout.text("\n".join(lines)))
    picks = [
        (title, value)
        for title, value in (
            ("🔁 Most played", _most_played_line(report)),
            ("⭐ Best", _best_line(report)),
        )
        if value
    ]
    if picks:
        body.append(layout.divider())
        body += [layout.block(title, value) for title, value in picks]
    things = "map, agent and gun" if t.extras_games else "map and agent"
    return layout.Page(
        f"Overview • {breakdowns.scope(report)}",
        Icon.STATS,
        headline="\n".join(headline),
        body=body,
        footnote=_footnote(
            report, f"Openers, rounds and every {things} are in the tabs"
        ),
    )


def playstyle(report: StatsReport, loading: bool = False) -> layout.Page:
    """The Playstyle tab: openers, party and lobby, and rounds (kept off the
    overview so it fits on one screen)."""
    t = report.totals
    body = []
    partial = (
        report.source == "live" and report.details_loaded < report.details_expected
    )
    if partial and loading:
        body.append(
            layout.block(
                "🩸 First bloods & placements",
                f"⏳ Loading ({report.details_loaded} of "
                f"{report.details_expected} games so far)",
            )
        )
    elif not report.details_skipped and report.details:
        fb, fd, games = t.fb, t.fd, t.fb_games
        avg = breakdowns.placement(t) or "–"
        rows = [
            ["First bloods", str(fb), f"{rules.ratio(fb, games):.1f} a game"],
            ["First deaths", str(fd), f"{rules.ratio(fd, games):.1f} a game"],
        ]
        if (won := t.fb_conversion) is not None:
            rows.append(["After FB", f"{won:.0f}%", "rounds won"])
        if (lost := breakdowns.first_death_lost(t)) is not None:
            rows.append(["After FD", lost.strip("*"), "rounds lost"])
        lines = [embeds.table(rows, right={1})]
        if trades := breakdowns.trades_line(t):
            lines.append(trades)
        lines.append(
            f"Average place {embeds.pill(avg)} • MVP {embeds.pill(str(t.mvp))} • "
            f"Top 3 {embeds.pill(str(t.top3))}"
        )
        body.append(
            layout.block(
                "🩸 Openers"
                + (
                    breakdowns.from_games(
                        report.details_loaded, report.details_expected
                    )
                    if partial
                    else ""
                ),
                "\n".join(lines),
            )
        )
    if lobby := _party_and_lobby(t):
        body.append(layout.block("👥 Party & lobby", lobby))
    if field := breakdowns.rounds_field(t):
        body.append(layout.block(*field))
    if not body:
        body.append(
            layout.block(
                "Nothing yet",
                "Openers and rounds show once a game is downloaded in full.",
            )
        )
    return layout.Page(
        f"Playstyle • {breakdowns.scope(report)}",
        "🩸",
        headline=_matches_line(report),
        body=body,
        footnote=_footnote(report),
    )


def _footnote(report: StatsReport, *first: str) -> str | None:
    """How many games the numbers come from and where they came from, for the
    bottom of the card."""
    notes = breakdowns.data_notes(report.totals, report.period == "all", overview=True)
    return " • ".join(p for p in (*first, _detail_note(report), *notes) if p) or None


PARTNERS_SHOWN = 3
MIN_PARTNER_GAMES = 3


def _wld(row: list[int]) -> str:
    """**5W-3L** (63%), with draws when there are any."""
    wins, losses, draws = row[:3]
    text = embeds.pill(embeds.record(wins, losses, draws))
    return f"{text} {rules.ratio(wins, wins + losses + draws) * 100:.0f}%"


def _party_and_lobby(t: rules.Totals) -> str:
    """Solo against party record, who they win with, and lobby ranks."""
    lines = []
    sides = [
        f"{label} {_wld(row)}"
        for label, row in (("Solo", t.solo), ("With a party", t.party))
        if sum(row)
    ]
    if sides:
        lines.append(" • ".join(sides))
    mates = sorted(
        (row for row in t.partners.values() if sum(row[:3]) >= MIN_PARTNER_GAMES),
        key=lambda row: (sum(row[:3]), row[0]),
        reverse=True,
    )[:PARTNERS_SHOWN]
    if mates:
        lines.append(
            embeds.table(
                [["Played with", "Record", "Win"]]
                + [
                    [
                        clip(row[3], PLAYER_WIDTH),
                        embeds.record(*row[:3]),
                        f"{rules.ratio(row[0], sum(row[:3])) * 100:.0f}%",
                    ]
                    for row in mates
                ],
                right={2},
            )
        )
    ranks = [
        f"{label} {labelled(icons.rank(name), f'**{name}**')}"
        for label, tiers in (
            ("You", t.own_tiers),
            ("Teammates", t.team_tiers),
            ("Enemies", t.enemy_tiers),
        )
        if (name := rules.avg_tier(tiers))
    ]
    if ranks:
        lines.append("Average rank • " + " • ".join(ranks))
    return "\n".join(lines)


def _score_lines(log: dict) -> list[str]:
    """ "🌿 4/20s • 2 • 🎯 1 ended 4/20" and "🥚 Goose eggs • 1", each only
    when the player has one (π has its own line, with its chance)."""
    out = []
    for line in SCORE_LINES[1:]:
        if n := log.get(line.mark, 0):
            exact = log.get(f"{line.mark}_end", 0) if line.ended else 0
            out.append(
                f"**{line.emoji()} {line.label}** • **{n}**"
                + (f" • {EXACT} **{exact}** ended {line.ended}" if exact else "")
            )
    return out


def _last_pi(report: StatsReport) -> str:
    """ " • 3 days ago": the newest pi game in the period (matches are
    newest first), or "" when none."""
    for m in report.matches:
        if is_pi(m.get("stats") or {}):
            moment = _started((m.get("meta") or {}).get("started_at"))
            return f" • {relative(moment)}" if moment else ""
    return ""


def _oldest_note(report: StatsReport) -> str:
    """All stored matches: how far back HenrikDev's copies go, so totals
    across acts say where they start."""
    if report.period != "all" or not report.matches:
        return ""
    moment = _started((report.matches[-1].get("meta") or {}).get("started_at"))
    return f" • from {embeds.date(moment)}, the oldest HenrikDev has" if moment else ""


def _old_act_note(report: StatsReport) -> str:
    """Says so when "This act" shows an older act because the player has no
    games in the act running now."""
    if not report.current_act or not report.season or not report.matches:
        return ""
    started = (report.matches[0].get("meta") or {}).get("started_at")
    last = f" (last game {embeds.date(rules.parse_time(started))})" if started else ""
    return (
        f"⏸️ **No games in {rules.act_label(report.current_act)} yet.** Showing "
        f"{rules.act_label(report.season)}, the last act they played{last}."
    )


MAP_AND_AGENT = (("Map", rules.map_of), ("Agent", rules.agent_of))


def _most_played_line(report: StatsReport) -> str:
    """The most-played map and agent: games, win rate, ACS."""
    return _map_and_agent(report, breakdowns.most_played)


def _best_line(report: StatsReport) -> str:
    """The best map and agent (win rate over 3+ games); the tabs show the rest."""
    return _map_and_agent(report, breakdowns.best)


def _map_and_agent(report: StatsReport, choose) -> str:
    parts = []
    for label, key in MAP_AND_AGENT:
        if found := choose(report.breakdown(key)):
            name, s = found
            agent = key is rules.agent_of
            parts.append(
                f"{label} {breakdowns.summary(breakdowns.named(name, agent), s)}"
            )
    return "\n".join(parts)


def match_pages(report: StatsReport) -> list[layout.Page]:
    """The period's matches, newest first, MATCHES_PER_PAGE to a page."""
    matches = report.matches
    total = max(1, -(-len(matches) // MATCHES_PER_PAGE))
    pages = []
    for i in range(total):
        chunk = matches[i * MATCHES_PER_PAGE : (i + 1) * MATCHES_PER_PAGE]
        record = embeds.record(
            *(sum(rules.outcome(m).result == r for m in chunk) for r in RESULTS)
        )
        pages.append(
            layout.Page(
                f"Matches • {breakdowns.scope(report)}",
                "📜",
                headline=f"Newest first • this page {embeds.pill(record)}"
                if chunk
                else "No matches.",
                # under the top: beside the rank picture the rows would wrap
                body=[layout.block("🎮 Games", _match_rows(chunk, report))]
                if chunk
                else [],
                footnote=f"Page {i + 1}/{total} • # place in the lobby • {PI} hit "
                "3/14 at some point",
            )
        )
    return pages


class StatsScreen(OwnedLayout):
    """Overview / Maps / Agents / Weapons / Matches / Last game tabs on one
    /valorant stats message (V2). Each tab's page is a layout.Page shown as a
    card, its buttons under it; a scoreboard gets a card per team.

    `load_game` reads one saved game by id: with it, the Matches tab can open
    any listed game's scoreboard. `refresh(screen, interaction)` looks the
    player up again (the Refresh button; none while games are loading)."""

    def __init__(
        self,
        report: StatsReport,
        owner_id: int | None,
        loading: bool = False,
        load_game: Callable[[str], Awaitable[dict | None]] | None = None,
        refresh: Callable[["StatsScreen", discord.Interaction], Awaitable[None]]
        | None = None,
        timeout: float | None = UNTIL_RESTART,
    ) -> None:
        super().__init__(
            owner_id,
            hint="Run `/valorant stats` to look for yourself.",
            timeout=timeout,
        )
        self.tab = "overview"
        self.page = 0
        # The map or agent open on its tab, or the game open on Matches.
        self.picked: str | None = None
        self.board: list[discord.ui.Item] | None = None  # the latest game's
        self.load_game = load_game
        self.refresh = refresh
        self.game_board: list[discord.ui.Item] | None = None  # the picked game's
        self.update_report(report, loading)

    @property
    def key(self) -> tuple[str, str, str]:
        """Who this screen shows, for the shared Refresh cooldown."""
        return ("stats", self.report.name.lower(), self.report.tag.lower())

    async def open_copy(self, interaction, pressed) -> bool:
        """Someone else's click: their own private copy of these stats (the
        same numbers, nothing looked up again), on the tab they pressed."""
        if self.loading:  # the copy wouldn't get the rest of the games
            await refuse(
                interaction, "These stats are still loading. Try again in a moment."
            )
            return True
        copy = StatsScreen(
            self.report,
            interaction.user.id,
            load_game=self.load_game,
            refresh=self.refresh,
            timeout=COPY_TIMEOUT,
        )
        copy.tab, copy.page = self.tab, self.page
        # A game open on Matches has its own cards: the copy shows the list.
        copy.picked = None if self.tab == "matches" else self.picked
        if tab := getattr(pressed, "tab_key", None):
            copy.tab, copy.page, copy.picked = tab, 0, None
        elif _picked(pressed, interaction) and self.tab in TAB_KEY:
            copy.picked = _picked(pressed, interaction)  # a map or an agent
        await copy.open(interaction, ephemeral=True)
        return True

    def update_report(self, report: StatsReport, loading: bool = False) -> None:
        """New numbers (more games loaded, or a Refresh); keeps the tab."""
        self.report, self.loading = report, loading
        self.matches = match_pages(report)
        latest = report.matches[0] if report.matches else None
        self.board = (
            scoreboard_cards(
                report.latest_details,
                report.puuid,
                report.latest_detail,
                self._game_stats(_id(latest)) if latest else None,
            )
            or self.board
        )
        self.page = min(self.page, len(self.matches) - 1)
        if self.tab == "last" and not self.board:
            self.tab = "overview"
        if self.tab == "weapons" and not report.totals.extras_games:
            self.tab = "overview"

    def current(self) -> layout.Page:
        """The open tab's page, unless it's a scoreboard (open_board)."""
        report = self.report
        if not report.totals_complete:
            return loading_page(report, self.loading)
        if self.tab == "matches":
            return self.matches[self.page]
        if self.tab in TAB_KIND and self.picked:
            return breakdowns.detail_page(report, TAB_KIND[self.tab], self.picked)
        if self.tab in BREAKDOWN_TABS:
            return BREAKDOWN_TABS[self.tab](report)
        if self.tab == "playstyle":
            return playstyle(report, self.loading)
        return stats_overview(report, self.loading)

    def page_items(self) -> list[discord.ui.Item]:
        """The open page under `## icon name#tag`, the rank's emblem beside
        its top."""
        report, rank = self.report, self.report.rank
        icon = rules.rank_icon(rank.tier) if rank else None
        return layout.page_items(
            player(report.name, report.tag),
            self.current(),
            icon,
            f"{rank.name} emblem" if rank else "",
        )

    def open_board(self) -> list[discord.ui.Item] | None:
        """The scoreboard's cards when the open tab shows one: Last game, or a
        game picked on Matches."""
        if not self.report.totals_complete:
            return None
        if self.tab == "matches" and self.picked:
            return self.game_board
        return self.board if self.tab == "last" else None

    def draw(self) -> None:
        menus = self._menus()  # they change what the card shows: inside it
        cards = self.open_board()
        if cards is None:
            failed = not (self.report.totals_complete or self.loading)
            color = Color.WARNING if failed else Color.INFO
            cards = [layout.card(*self.page_items(), *menus, color=color)]
        elif menus:  # a game's scoreboard: the game menu goes in its first card
            first = cards[0]  # kept between draws: a copy holds the menu
            cards = [
                layout.card(
                    *map(copy, first.children), *menus, color=first.accent_colour
                ),
                *cards[1:],
            ]
        for item in [*cards, *self._controls()]:  # the buttons under the cards
            self.add_item(item)

    def _tracker(self) -> discord.ui.Button:
        return discord.ui.Button(
            label="Tracker.gg",
            url=rules.tracker_link(self.report.name, self.report.tag),
        )

    def _controls(self) -> list[discord.ui.Item]:
        """The rows under the page: tabs, then Last game, Refresh and the
        link, then page buttons where the tab has them."""
        if not self.report.totals_complete:  # loading screen: just the link
            return [layout.row(self._tracker())]
        tabs = [
            self._tab("Overview", Icon.STATS, "overview"),
            self._tab("Playstyle", "🩸", "playstyle"),
            self._tab("Maps", "🗺️", "maps"),
            self._tab("Agents", "🧑‍🚀", "agents"),
        ]
        if self.report.totals.extras_games:
            tabs.append(self._tab("Weapons", "🔫", "weapons"))
        # a row holds 5 buttons: the games go on the second, beside Last game
        second = [self._tab("Matches", "📜", "matches")]
        if self.board:
            second.append(self._tab("Last game", "🎮", "last"))
        if self.refresh is not None:
            second.append(
                layout.button(
                    "Refresh",
                    None if self.loading else partial(self.refresh, self),
                    emoji="🔄",
                )
            )
        rows = [layout.row(*tabs), layout.row(*second, self._tracker())]
        if self.tab == "matches" and len(self.matches) > 1 and not self.picked:
            rows.append(
                layout.row(*page_buttons(self.page, len(self.matches), self._turn))
            )
        return rows

    def _menus(self) -> list[discord.ui.ActionRow]:
        """The open tab's menu: a map, an agent, or a game on Matches."""
        if not self.report.totals_complete:
            return []
        if self.tab in TAB_KEY:
            return [layout.row(self._picker())]
        if self.tab == "matches" and self.load_game and self._page_matches():
            return [layout.row(self._game_picker())]
        return []

    def _tab(self, label, emoji, tab) -> discord.ui.Button:
        async def show(interaction: discord.Interaction) -> None:
            if tab != self.tab:
                self.tab, self.page = tab, 0
            self.picked = None  # back to the list (same page)
            await self.show(interaction)

        # On a map's or agent's page (or a game's), its tab goes back to the list.
        return tab_button(
            label, emoji, self.tab == tab, show, reopen=bool(self.picked), key=tab
        )

    def _page_matches(self) -> list[dict]:
        """This page's games that have an id (needed to open one)."""
        start = self.page * MATCHES_PER_PAGE
        chunk = self.report.matches[start : start + MATCHES_PER_PAGE]
        return [m for m in chunk if (m.get("meta") or {}).get("id")]

    def _game_picker(self) -> discord.ui.Select:
        """Open one of this page's games: its full scoreboard."""
        options = []
        for match in self._page_matches():
            mid = match["meta"]["id"]
            if mid not in {o.value for o in options}:
                label, about = _match_option(match)
                options.append(
                    discord.SelectOption(
                        label=label,
                        description=about,
                        emoji=as_emoji(icons.agent(_agent(match.get("stats") or {}))),
                        value=mid,
                        default=mid == self.picked,
                    )
                )
        select = discord.ui.Select(
            placeholder="Pick a game for its scoreboard…", options=options
        )

        async def pick(interaction: discord.Interaction) -> None:
            mid = select.values[0]
            game = await self.load_game(mid)
            if not game:
                await refuse(
                    interaction,
                    "That game's scoreboard isn't saved yet. "
                    "Try again once the stats finish loading.",
                )
                return
            self.game_board = scoreboard_cards(
                rules.game_scoreboard(game),
                self.report.puuid,
                rules.game_detail(game),
                self._game_stats(mid, game),
            )
            self.picked = mid
            await self.show(interaction)

        select.callback = pick
        return select

    def _game_stats(self, mid: str | None, game: dict | None = None) -> str | None:
        """The player's openers, trades, rounds and spike sites in one game,
        from its record in the report; or from the saved `game` when the
        report's record lacks the game's details (older stored matches)."""
        report = self.report
        if not mid:
            return None
        record = next((m for m in report.matches if _id(m) == mid), None)
        details = report.details
        if game and (record is None or mid not in details):
            record = rules.record_for(game, report.puuid) or record
            details = {mid: rules.game_detail(game)}
        if record is None:
            return None
        return breakdowns.game_summary(rules.totals([record], details, report.puuid))

    def _picker(self) -> discord.ui.Select:
        """Open one map or agent: its agents or maps, sides and guns."""
        kind = TAB_KIND[self.tab]
        rows = list(self.report.breakdown(TAB_KEY[self.tab]).items())[:PICK_OPTIONS]
        select = discord.ui.Select(
            placeholder=f"Pick a{'n' if kind == 'agent' else ''} {kind}…",
            options=[
                discord.SelectOption(
                    label=name,
                    description=f"{breakdowns.games(t.matches)} • {t.win_rate:.0f}% wins",
                    emoji=as_emoji(icons.agent(name)) if kind == "agent" else None,
                    default=name == self.picked,
                )
                for name, t in rows
            ],
        )

        async def pick(interaction: discord.Interaction) -> None:
            self.picked = select.values[0]
            await self.show(interaction)

        select.callback = pick
        return select

    async def _turn(self, interaction: discord.Interaction, page: int) -> None:
        self.page, self.picked = page, None
        await self.show(interaction)


def _picked(pressed, interaction: discord.Interaction) -> str | None:
    """What someone picked, when the click was a menu's."""
    values = (interaction.data or {}).get("values")
    return values[0] if isinstance(pressed, discord.ui.Select) and values else None


def scoreboard_cards(
    details: dict | None,
    puuid: str | None,
    detail: rules.MatchDetail | None = None,
    you: str | None = None,
) -> list[discord.ui.Item] | None:
    """The full scoreboard of one match (v2 /match payload) as cards: the
    result with the key, a card per team in its colour, then `you`
    (breakdowns.game_summary)."""
    if not details or not details.get("data"):
        return None
    data = details["data"]
    meta = data.get("metadata") or {}
    red, blue = rules.match_scores(details)
    rounds = red + blue
    parsed = detail or rules.match_detail(details)
    color = GREY  # not in the game: no win or loss to colour
    yours = parsed.teams.get(puuid) if puuid else None
    side = ""
    if yours in ("red", "blue"):  # how it went for them, their score first
        o = rules.Outcome(*((red, blue) if yours == "red" else (blue, red)))
        result = f"{OUTCOME_WORD[o.result]} {o.team_score}-{o.enemy_score}"
        side = f" • you were {'🔴 Red' if yours == 'red' else '🔵 Blue'}"
        color = OUTCOME_COLOR[o.result]  # the card says how it went
    elif red == blue:
        result = f"Draw {red}-{blue}"
    else:  # not in the game: say who won
        result = f"{'Red' if red > blue else 'Blue'} Victory {max(red, blue)}-{min(red, blue)}"
    map_name = meta.get("map")
    map_name = map_name.get("name") if isinstance(map_name, dict) else map_name
    players = rules.match_players(details)
    head = f"## {result}\n{map_name or 'Unknown map'} • {meta.get('mode', 'Unknown')}{side}"
    if meta.get("started_at"):
        try:
            head += f"\n-# Played {embeds.full(rules.parse_time(meta['started_at']))}"
        except ValueError:
            pass  # no time, then
    if me := next((p for p in players if puuid and p.get("puuid") == puuid), None):
        head += "\n" + _your_pills(me, parsed)
    cards = [
        layout.card(
            layout.text(head),
            layout.small(
                f"Rounds {rounds} • ➤ you • # place by ACS (1-10) • "
                "🩸 first bloods • 💀 first deaths (under each team)"
            ),
            color=color,
        )
    ]

    def row(p: dict) -> list[str]:
        stats = p.get("stats") or {}
        pid = p.get("puuid", "")
        mark = "➤" if pid == puuid else ""
        return [
            mark + clip(p.get("name", "?"), PLAYER_WIDTH - len(mark)),
            f"{stats.get('kills', 0)}/{stats.get('deaths', 0)}/{stats.get('assists', 0)}",
            str(parsed.acs.get(pid, 0)),
            str(parsed.placement(pid) or "?"),
        ]

    def who(p: dict) -> str:
        """A player under the table: rank, first bloods and deaths."""
        pid = p.get("puuid", "")
        fb = parsed.first_bloods.get(pid, 0)
        fd = parsed.first_deaths.get(pid, 0)
        parts = [
            p.get("name", "?"),
            _rank_named(p.get("currenttier_patched")),
            " ".join(b for b in (fb and f"🩸{fb}", fd and f"💀{fd}") if b),
        ]
        return " • ".join(part for part in parts if part)

    teams = (("red", "🔴", red, RED), ("blue", "🔵", blue, BLUE))
    for team, emoji, score, team_color in teams:
        members = sorted(
            (p for p in players if (p.get("team") or "").lower() == team),
            key=lambda p: parsed.acs.get(p.get("puuid", ""), 0),
            reverse=True,
        )
        name = f"{emoji} {team.title()} Team ({score})" + _team_extras(
            parsed, [p.get("puuid", "") for p in members]
        )
        body = (
            embeds.icon_rows(  # each player's agent face in front of their row
                [SCOREBOARD_HEADER] + [row(p) for p in members],
                ["🧑‍🚀"] + [icons.agent(_agent(p)) for p in members],
                right={2, 3},
            )
            if members
            else "No players"
        )
        ranks = "\n".join(who(p) for p in members)
        cards.append(
            layout.card(
                layout.text(f"**{name}**\n{body}"),  # 5 rows of cut names: always short
                layout.small(clip(ranks, RANKS_LIMIT)),
                color=team_color,
            )
        )
    if you:
        cards.append(
            layout.card(layout.text(f"**📊 Your game**\n{clip(you, YOU_LIMIT)}"))
        )
    return cards


PLAYER_WIDTH = 12  # names cut to this in a scoreboard, so a row fits a phone
SCOREBOARD_HEADER = ["Player", "K/D/A", "ACS", "#"]  # # = place
OUTCOME_COLOR = {"win": Color.SUCCESS, "loss": Color.FAILURE, "draw": GREY}


def _your_pills(me: dict, parsed: rules.MatchDetail) -> str:
    """Your game at a glance: `18/12/4` `ACS 260` `HS 25%` `#2`."""
    stats = me.get("stats") or {}
    pid = me.get("puuid", "")
    hs = rules.hs_percent(
        stats.get("headshots", 0), stats.get("bodyshots", 0), stats.get("legshots", 0)
    )
    pills = [
        f"{stats.get('kills', 0)}/{stats.get('deaths', 0)}/{stats.get('assists', 0)}",
        f"ACS {parsed.acs.get(pid, 0)}",
        f"HS {hs:.0f}%",
    ]
    if place := parsed.placement(pid):
        pills.append("MVP" if place == 1 else f"#{place} of 10")
    return labelled(icons.agent(_agent(me)), " ".join(map(embeds.pill, pills)))


def _team_extras(detail: rules.MatchDetail, team: list[str]) -> str:
    """ " • Avg Gold 2 • Parties 3+2" for a team's header: its ranked players'
    average rank and its parties of two or more."""
    parts = []
    tiers = [t for pid in team if (t := detail.tiers.get(pid)) and t >= 3]
    if avg := rules.avg_tier(tiers):
        parts.append(f"Avg {avg}")
    sizes: dict[str, int] = {}
    for pid in team:
        if party := detail.parties.get(pid):
            sizes[party] = sizes.get(party, 0) + 1
    if groups := sorted((n for n in sizes.values() if n > 1), reverse=True):
        parts.append(
            "5-stack" if groups == [5] else "Party " + "+".join(map(str, groups))
        )
    return "".join(f" • {p}" for p in parts)


# ---------------- /valorant mmr ----------------


RR_HEADER = ["RR", "Map", "Rank after", ""]


def _history_map(row: dict) -> str:
    found = row.get("map")
    name = found.get("name") if isinstance(found, dict) else found
    return clip(name or "?", MAP_WIDTH)


def _rr_rows(matches: list[dict]) -> str:
    """Each game's RR as a row: ✅/❌ in front, then the RR won or lost, the
    map and the rank it left them on (↩️ RR refunded behind)."""
    rows, marks, after = [RR_HEADER], ["🏁"], [""]
    for m in matches:
        marks.append(RESULT_EMOJI[rules.history_result(m)])
        if rules.is_placement(m):  # its result, but no RR won or lost
            rows.append(["-", _history_map(m), "Placement", ""])
            after.append("")
            continue
        change = m.get("last_change", 0) or 0
        tier = (m.get("tier") or {}).get("name") or rules.tier_name(
            rules.elo_tier(m.get("elo", 0))
        )
        rows.append(
            [
                f"{change:+d}" if change else "0",
                _history_map(m),
                tier,
                str(m.get("elo", 0) % 100),
            ]
        )
        after.append(f"↩️+{m['refunded_rr']}" if m.get("refunded_rr") else "")
    return embeds.icon_rows(rows, marks, right={0, 3}, after=after)


CHART_FILE = "rr.png"  # the chart.rr_chart image the screen shows
MAX_RR_ENTRIES = 20  # RR per match: the newest this many (a row each)


def _per_result(s: rules.MMRSummary) -> str:
    parts = []
    if s.avg_gain is not None:
        parts.append(f"per win {embeds.pill(f'{s.avg_gain:+.0f} RR')}")
    if s.avg_loss is not None:
        parts.append(f"per loss {embeds.pill(f'{s.avg_loss:+.0f} RR')}")
    return ("Average " + " • ".join(parts)) if parts else ""


async def chart_png(summary: rules.MMRSummary | None) -> bytes | None:
    """The RR chart, or None (no games, or it failed: the rank still matters
    more than the picture)."""
    if summary is None or not summary.rated:  # placement games have no RR
        return None
    try:
        return await asyncio.to_thread(chart.rr_chart, summary)
    except Exception:
        logger.exception("[VALORANT] RR chart failed")
        return None


def _mmr_summary_text(s: rules.MMRSummary, rank: rules.Rank) -> str:
    """RR change and record, where the RR went, and RR per win and loss.
    Placement games count in the record when their result is known, never
    in the RR."""
    record = embeds.pill(embeds.record(s.wins, s.losses, s.draws))
    if s.wins + s.losses + s.draws:
        record += f" {s.win_rate * 100:.0f}%"
    games = breakdowns.games(len(s.matches))
    if s.placements:
        games += f" ({s.placements} placement)"
    lines = [f"{record} • {games}"]
    if s.rated:
        lines[0] = f"{embeds.pill(f'{s.rr_change:+d} RR')} • " + lines[0]
        lines.append(
            f"📈 {_rank_named(s.start_rank)} {embeds.pill(f'{s.start_elo % 100} RR')} → "
            f"{_rank_named(rank.name)} {embeds.pill(f'{rank.rr} RR')}"
        )
    if per := _per_result(s):
        lines.append(per)
    return "\n".join(lines)


def _freshness(updated: datetime | None) -> str:
    """When the rank was read: answers are cached for a few minutes, so only
    a Refresh can say "just now"."""
    if updated is None:
        return "May be a few minutes old: press Refresh for the latest"
    return f"Updated {relative(updated)}"


def mmr_items(
    report: MMRReport,
    period: str,
    summary: rules.MMRSummary | None,
    updated: datetime | None,
    chart_shown: bool,
) -> list:
    """The /valorant mmr card's contents, above its menu and buttons."""
    rank = report.rank
    label = rules.period_label(period)
    head = f"## 🎯 {player(report.name, report.tag)} • {label}\n{_rank_line(rank)}"
    icon = rules.rank_icon(rank.tier) if rank else None
    found = [layout.top(head, icon, f"{rank.name} emblem" if rank else "Rank emblem")]
    if summary is None:
        found.append(
            layout.text(
                f"No ranked matches ({label.lower()}). Pick a longer time below "
                "to see older games."
            )
        )
        return [*found, layout.small(_freshness(updated))]
    s = summary
    hours = rules.period_hours(period) or 24
    moment = embeds.clock if hours <= 24 else embeds.full
    found += [
        layout.text(_mmr_summary_text(s, rank)),
        layout.small(f"First match {moment(s.first_at)} • Latest {moment(s.last_at)}"),
    ]
    if chart_shown:
        found.append(
            discord.ui.MediaGallery(
                discord.MediaGalleryItem(f"attachment://{CHART_FILE}")
            )
        )
    shown = s.matches[:MAX_RR_ENTRIES]
    rows = _rr_rows(shown)
    older = len(s.matches) - len(shown)
    if older:
        rows += f"\n-# …and {older} older"
    found.append(layout.text(f"**RR per match** (newest first)\n{rows}"))
    notes = [_freshness(updated)]
    if any(m.get("refunded_rr") for m in shown):
        notes.append("↩️ = RR refunded")
    return [*found, layout.small(" • ".join(notes))]


class MMRScreen(OwnedLayout):
    """/valorant mmr: rank, RR over a period with its chart, and RR per match.
    The period menu re-reads the history already loaded (no API call); Refresh
    looks the player up again through `refresh(screen, interaction)`."""

    def __init__(
        self,
        report: MMRReport,
        owner_id: int,
        region: str | None,
        refresh: Callable[["MMRScreen", discord.Interaction], Awaitable[None]],
        timeout: float | None = UNTIL_RESTART,
    ) -> None:
        super().__init__(
            owner_id,
            hint="Run `/valorant mmr` to look someone up.",
            timeout=timeout,
        )
        self.report, self.region, self.refresh = report, region, refresh
        self.period = report.period
        self.updated: datetime | None = None  # set by a Refresh (fresh data)
        self.chart_shown = False
        self._drawing = asyncio.Lock()  # a time pick and a Refresh take turns
        self._summaries: dict[str, rules.MMRSummary | None] = {}  # by period
        self._charts: dict[str, bytes | None] = {}  # PNGs by period

    @property
    def key(self) -> tuple[str, str, str]:
        """Who this screen shows, for the shared Refresh cooldown."""
        return ("mmr", self.report.name.lower(), self.report.tag.lower())

    async def open_copy(self, interaction, pressed) -> bool:
        """Someone else's click: their own private copy (the same history,
        nothing looked up again), on the period they picked."""
        await interaction.response.defer(ephemeral=True, thinking=True)  # a chart
        copy = MMRScreen(
            self.report,
            interaction.user.id,
            self.region,
            self.refresh,
            timeout=COPY_TIMEOUT,
        )
        copy.period, copy.updated = self.period, self.updated
        copy._summaries, copy._charts = dict(self._summaries), dict(self._charts)
        if picked := _picked(pressed, interaction):
            copy.period = picked
        file = await copy.chart()
        await copy.open(interaction, ephemeral=True, **({"file": file} if file else {}))
        return True

    def summary(self) -> rules.MMRSummary | None:
        """The period's RR movement, from the history already loaded."""
        if self.period not in self._summaries:
            found = self.report.summary
            if self.report.history is not None and self.period != self.report.period:
                hours = rules.period_hours(self.period) or 24
                since = utcnow() - timedelta(hours=hours)
                found = rules.summarize_mmr(self.report.history, since)
            self._summaries[self.period] = found
        return self._summaries[self.period]

    async def chart(self) -> discord.File | None:
        """The period's chart (drawn once per period); remembers whether it's shown."""
        if self.period not in self._charts:
            self._charts[self.period] = await chart_png(self.summary())
        png = self._charts[self.period]
        self.chart_shown = png is not None
        return discord.File(BytesIO(png), filename=CHART_FILE) if png else None

    async def reload(self, interaction: discord.Interaction, report: MMRReport) -> None:
        """Show a fresh lookup (Refresh) on the message, keeping the period."""
        async with self._drawing:
            self.report, self.updated = report, utcnow()
            self._summaries, self._charts = {}, {}
            await self._redraw_with_chart(interaction)

    async def _redraw_with_chart(self, interaction: discord.Interaction) -> None:
        """The chart and the card that shows it go out in one edit."""
        file = await self.chart()
        await self.show(interaction, attachments=[file] if file else [])

    def draw(self) -> None:
        summary = self.summary()
        color = Color.INFO
        if summary is not None and summary.rr_change:
            color = Color.SUCCESS if summary.rr_change > 0 else Color.FAILURE
        periods = discord.ui.Select(
            placeholder="How far back to look",
            options=[
                discord.SelectOption(label=label, value=key, default=key == self.period)
                for key, (label, _) in rules.MMR_PERIODS.items()
            ],
        )
        periods.callback = self._pick_period
        refresh = layout.button("Refresh", partial(self.refresh, self), emoji="🔄")
        self.add_item(
            layout.card(
                *mmr_items(
                    self.report, self.period, summary, self.updated, self.chart_shown
                ),
                layout.row(periods),  # picks what the card shows: inside it
                color=color,
            )
        )
        tracker = layout.button(
            "Tracker.gg", url=rules.tracker_link(self.report.name, self.report.tag)
        )
        self.add_item(layout.row(refresh, tracker))  # the whole message: under it

    async def _pick_period(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()  # drawing the chart takes a moment
        async with self._drawing:
            self.period = interaction.data["values"][0]
            await self._redraw_with_chart(interaction)


# ---------------- /valorant leaderboard ----------------


BOARD_KEY = "valorant_board"  # its lasting pages (the daily post)
BOARD_TITLE = f"{Icon.WIN} Valorant Leaderboard"
BOARD_EMPTY = "No ranked players yet. Use `/valorant mmr` to add one."


def board_lines(players: list[dict], start: int) -> str:
    """One short line per player (no update time: it would wrap on phones),
    numbered from `start` (0-based)."""
    if not players:
        return BOARD_EMPTY
    return embeds.board_rows(
        [
            (p.get("place", i), player(p["name"], p["tag"]), p["rank"], str(p["elo"]))
            for i, p in enumerate(players, start=start + 1)
        ],
        [icons.rank(p["rank"]) for p in players],
        "RR",
    )


def updated(players: list[dict]):
    """When the board's newest rank was saved (None for an empty board)."""
    return layout.newest(rules.saved_at(p.get("last_updated")) for p in players)


def board_items(rows: list[dict], start: int) -> list[discord.ui.Item]:
    return [layout.heading(BOARD_TITLE), layout.text(board_lines(rows, start))]


def board_post(players: list[dict], page: int) -> layout.Post:
    """A page of the nightly post: anyone can page through it, for good."""
    return layout.lasting_list(
        BOARD_KEY,
        players,
        PER_PAGE,
        board_items,
        page,
        embeds.plural(len(players), "player"),
        layout.ranks_updated(updated(players)),
    )


def pi_all_time_note(board: PiBoard) -> str:
    """When All time counts from: its oldest game with full data."""
    moment = _started(board.since)
    start = f"Counting from {embeds.date(moment)}" if moment else "Saved games only"
    return (
        f"{start}. A game counts once it's downloaded in full; "
        "more are downloaded through the day."
    )


def _started(started: str | None):
    """A game's start from the API's time (None when unknown or unreadable)."""
    try:
        return rules.parse_time(started) if started else None
    except ValueError:
        return None


def pi_lines(
    players: list[dict], start: int, line: ScoreLine | None = None, act: bool = False
) -> str:
    """A score line's tab (Games pied unless given), most games first: like
    the Ranks tab's rows (rank icon, a lined-up box of place, games and, for a
    score a game can end on, games that ended on it, then the full name). No
    medals or last-game time: the place is in the box, and a time after the
    name would wrap on a phone."""
    line = line or SCORE_LINES[0]
    if not players:
        return f"{line.nobody} {'this act ' if act else ''}yet."
    rows = [["#", line.column] + (["Exact"] if line.ended else [])]
    after = ["Player"]
    for i, p in enumerate(players, start=start + 1):
        exact = p.get("exact", 0)
        rows.append(
            [str(p.get("place", i)), str(p["count"])]
            + ([str(exact) if exact else "-"] if line.ended else [])
        )
        after.append(embeds.player_name(player(p["name"], p["tag"])))
    ranks = [icons.rank(p.get("rank")) for p in players]
    return embeds.icon_rows(
        rows, [line.emoji(), *ranks], right=set(range(len(rows[0]))), after=after
    )


def share_lines(players: list[dict], start: int, line: ShareLine, act: bool) -> str:
    """An Openers or MVP board: place, the count out of the player's rounds
    or games and its share, like the score lines' rows (rank icon, a
    lined-up box, the name)."""
    if not players:
        return (
            f"Nobody has {MIN_SHARE_GAMES} games saved {'this act ' if act else ''}yet."
        )
    rows = [["#", f"{line.column}/{line.per}", "%"]]
    after = ["Player"]
    for i, p in enumerate(players, start=start + 1):
        rows.append(
            [str(p.get("place", i)), f"{p['count']:,}/{p[line.per]:,}",
             f"{100 * p['rate']:.1f}%"]
        )  # fmt: skip
        after.append(embeds.player_name(player(p["name"], p["tag"])))
    ranks = [icons.rank(p.get("rank")) for p in players]
    return embeds.icon_rows(rows, [line.emoji, *ranks], right={0, 1, 2}, after=after)


def pi_act_read(board: PiBoard) -> str:
    """The This act footer: which act, and how many of its games are read."""
    return (
        f"{rules.act_label(board.act)} • {embeds.plural(board.act_read, 'game')} read"
    )


def pi_read(board: PiBoard) -> str:
    """How much of the leaderboard players' games Games pied has read: the
    ones downloaded, out of every one on their match lists."""
    if board.read >= board.known:
        return f"All {embeds.plural(board.read, 'game')} read"
    return f"{board.read:,}/{board.known:,} games read"


LIST_KEY = "valorant_list"  # /valorant leaderboard's lasting screen (decision 0015)
RANKS_TAB = "ranks"


@dataclass(frozen=True)
class Board:
    """One option of /valorant leaderboard's board menu."""

    key: str  # RANKS_TAB, a score line (LINES) or a share board (SHARE)
    label: str
    emoji: Callable[[], str]
    about: str  # the option's description


def boards() -> list[Board]:
    """Every board, as the menu lists them: ranks, the score lines, then the
    share boards."""
    return [
        Board(RANKS_TAB, "Ranks", lambda: Icon.WIN, "Current rank and RR"),
        # A score line's own emoji (π) only once loaded: an option's emoji must
        # be a real one, so until then its stand-in goes in the label.
        *(Board(line.mark, line.label if line.icon() else
                f"{line.fallback} {line.label}", line.icon,
                line.meaning.split(" • ")[0])
          for line in SCORE_LINES),
        *(Board(line.mark, line.heading, lambda line=line: line.emoji, line.meaning)
          for line in SHARE_LINES),
    ]  # fmt: skip


BOARDS = {RANKS_TAB, *LINES, *SHARE}
OLD_TABS = {"openers", "mvp"}  # tabs (before the menu) whose board came after


@dataclass(frozen=True)
class BoardState:
    """What /valorant leaderboard shows, as its controls carry it: the board
    (BOARDS), this act or all time, and the page. `str()` is the state a
    control draws."""

    board: str = RANKS_TAB
    all_time: bool = False
    page: int = 0

    def __str__(self) -> str:
        span = "t" if self.all_time else "a"
        return f"{self.board}.{span}.{self.page}"

    @classmethod
    def read(cls, state: str) -> "BoardState":
        """The state a control names; the Ranks board for anything it can't
        read. Buttons from before the menu said "tab.span.board.page"."""
        parts = state.split(".")
        if len(parts) >= 4:
            tab, span, board, page = parts[:4]
            board = board if tab in OLD_TABS else tab
        else:
            board, span, page = (parts + ["", "", ""])[:3]
        if board not in BOARDS:
            board = RANKS_TAB
        return cls(board, span == "t", layout.page_number(page))

    @property
    def counted(self) -> bool:
        """Read from saved games (a score line or a share board), not ranks."""
        return self.board != RANKS_TAB

    def to(self, **changes) -> str:
        return str(replace(self, **changes))


def leaderboard_post(
    players: list[dict], pied: PiBoard | None, state: BoardState, owner: int
) -> layout.Post:
    """/valorant leaderboard in pages of 10, for the person who asked: one
    board at a time, picked in a menu inside the card (ranks, the score
    lines, the share boards: boards()), the counted ones read from saved
    games, this act or all time. Lasting: every click draws it again from the
    board as it is then, also after a restart. `pied` is needed for a
    counted board."""
    act = state.counted and not state.all_time and bool(pied.act)
    rows = pied.ranked(state.board, act) if state.counted else players
    pages = page_count(len(rows), PER_PAGE)
    page = clamp(state.page, pages)
    start = page * PER_PAGE
    shown = rows[start : start + PER_PAGE]

    def footer(*parts: str) -> discord.ui.TextDisplay:
        if pages > 1:
            parts = (f"Page {page + 1}/{pages}", *parts)
        return layout.small(" • ".join(parts))

    def spans() -> list[discord.ui.ActionRow]:
        """This act / All time, inside a counted board's card."""
        if not pied.act:
            return []
        return [layout.row(
            *(
                lasting.tab(LIST_KEY, owner, slot, state.to(all_time=all_time, page=0),
                            label, None, state.all_time == all_time)
                for slot, label, all_time in (("sa", "This act", False),
                                              ("st", "All time", True))
            )
        )]  # fmt: skip

    picker = layout.row(
        lasting.menu(
            LIST_KEY,
            owner,
            "b",
            [
                discord.SelectOption(
                    label=b.label,
                    value=state.to(board=b.key, page=0),
                    emoji=as_emoji(b.emoji()),  # None while it isn't loaded
                    description=clip(b.about, 100),
                    default=b.key == state.board,
                )
                for b in boards()
            ],
            "Pick a board",
        )
    )
    count = embeds.plural(len(rows), "player")
    read = (pi_act_read(pied) if act else pi_read(pied)) if state.counted else ""
    all_time_note = [] if act or not state.counted else [
        layout.small(pi_all_time_note(pied))
    ]  # fmt: skip
    if line := SHARE.get(state.board):
        items = [
            layout.heading(f"{line.emoji} {line.heading}"),
            picker,
            *spans(),
            layout.text(share_lines(shown, start, line, act)),
            layout.small(
                f"{line.meaning} • % of {line.per}, so more games don't mean a "
                f"higher place • {MIN_SHARE_GAMES}+ games"
            ),
            *all_time_note,
            footer(count, read),
        ]
    elif line := LINES.get(state.board):
        items = [
            layout.heading(f"{line.emoji()} {line.heading}"),
            picker,
            *spans(),
            layout.text(pi_lines(shown, start, line, act)),
            layout.small(line.meaning),
            *all_time_note,
            footer(count, read),
        ]
    else:
        heading, text = board_items(shown, start)
        items = [
            heading,
            picker,
            text,
            footer(count, layout.ranks_updated(updated(players))),
        ]
    nav = lasting.pages(LIST_KEY, owner, page, pages, lambda p: state.to(page=p))
    return layout.Post(layout.card(*items), *([layout.row(*nav)] if pages > 1 else []))


def _pied_line(entry: dict, board: PiBoard | None) -> str:
    """ "π Games pied • 2 this act (#4) • 5 all time (#2)", then
    "🎯 Ended 3/14 • 0 this act • 1 all time" when one ended on it, then the
    same for 4/20s and goose eggs when the player has one; "" before any game
    is read."""
    if board is None or not board.read:
        return ""
    key = (entry["name"].lower(), entry["tag"].lower())

    def row(rows: list[dict]) -> dict:
        return next(
            (r for r in rows if (r["name"].lower(), r["tag"].lower()) == key), {}
        )

    lines = []
    for line in SCORE_LINES:
        spans = [("this act", row(board.ranked(line.mark, True)))] if board.act else []
        spans.append(("all time", row(board.ranked(line.mark, False))))
        if line.mark != "pi" and not any(r.get("count") for _, r in spans):
            continue
        counts = [
            f"**{r.get('count', 0)}**" + (f" (#{r['place']})" if r.get("place") else "")
            + f" {span}"
            for span, r in spans
        ]  # fmt: skip
        lines.append(embeds.fact(f"{line.emoji()} {line.label}", " • ".join(counts)))
        if line.ended and any(r.get("exact") for _, r in spans):
            exact = [f"**{r.get('exact', 0)}** {span}" for span, r in spans]
            lines.append(embeds.fact(f"{EXACT} Ended {line.ended}", " • ".join(exact)))
    for line in SHARE_LINES:  # "🩸 First bloods • 14.2% this act (#3) • ..."
        if line.lowest:
            continue  # the same share as its highest twin
        spans = [("this act", row(board.ranked(line.mark, True)))] if board.act else []
        spans.append(("all time", row(board.ranked(line.mark, False))))
        shares = [
            f"**{100 * r['rate']:.1f}%** (#{r['place']}) {span}"
            for span, r in spans
            if r.get(line.per)
        ]
        if shares:
            lines.append(embeds.fact(f"{line.emoji} {line.label}", " • ".join(shares)))
    return "\n".join(lines)


class PlacementCard(OwnedLayout):
    """One player's place on the board (/valorant leaderboard name tag):
    their place, rank and score lines beside the rank's emblem, and a Stats
    button anyone can press (it opens the player's /valorant stats for them)."""

    def __init__(
        self,
        entry: dict,
        total: int,
        pied: PiBoard | None,
        open_stats: Callable[[discord.Interaction], Awaitable[None]],
    ) -> None:
        super().__init__(None, timeout=UNTIL_RESTART)
        self.entry, self.total, self.pied = entry, total, pied
        self.open_stats = open_stats

    def draw(self) -> None:
        entry = self.entry
        rank = f"{labelled(icons.rank(entry['rank']), f'**{entry["rank"]}**')}"
        lines = [
            f"**#{entry['place']}** of {embeds.plural(self.total, 'player')}",
            f"{rank} • {entry['elo']} RR",
        ]
        moment = rules.saved_at(entry.get("last_updated"))
        page = layout.Page(
            "Leaderboard",
            Icon.WIN,
            headline="\n".join(lines),
            body=[layout.text(line)] if (line := _pied_line(entry, self.pied)) else [],
            footnote=f"Rank updated {relative(moment)}" if moment else None,
        )
        # RANK_ORDER counts one above the API's tier numbers; Unrated has none
        value = rules.rank_value(entry["rank"])
        icon = rules.rank_icon(value - 1) if value > 0 else None
        self.add_item(
            layout.card(
                *layout.page_items(
                    player(entry["name"], entry["tag"]),
                    page,
                    icon,
                    f"{entry['rank']} emblem",
                )
            )
        )
        stats = layout.button("Stats", self.open_stats, emoji=Icon.STATS)
        stats.anyone = True
        self.add_item(layout.row(stats))
