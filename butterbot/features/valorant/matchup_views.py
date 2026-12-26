"""/valorant matchup: a panel to pick a lineup (players, the map, agents)
with menus instead of typed names, then its prediction and records."""

import discord

from butterbot.core import embeds, layout
from butterbot.core.app_emojis import as_emoji, labelled
from butterbot.core.layout import OwnedLayout
from butterbot.features.valorant import icons
from butterbot.features.valorant.rules import matchup
from butterbot.features.valorant.rules.matchup import MAX_TEAM, Played, Record, Report

ANY = "any"  # the agent menu's "Any agent"
TITLE = "🗺️ Matchup"
MENU_SIZE = 25  # Discord's most options in one menu
# Custom emojis in one message's menus: Discord failed the edit (500) at
# 120 (five agent menus of 24) and took 96, so the agent menus share this
EMOJI_BUDGET = 80
PLAYER_MENUS = 2  # menus of players: the 50 with the most saved games
NO_GAMES = (
    "The bot has no saved Competitive games yet. Run `/valorant stats` for a "
    "player and it starts saving theirs."
)
ROUGH = "The estimate is rough: Competitive games are matched close to 50/50."


def record_text(r: Record) -> str:
    """'**14W-6L** 70%', marked when there are few games."""
    if not r.games:
        return "no games"
    text = f"**{embeds.record(r.wins, r.losses, r.draws)}** {r.rate:.0%}"
    return f"{text} (few games)" if r.few else text


class MatchupPanel(OwnedLayout):
    """Pick the players (up to five), the map and agents, then Show report.
    Menus list only players, maps and agents that have saved games."""

    def __init__(
        self,
        owner_id: int,
        played: dict[str, list[Played]],
        names: dict[str, tuple[str, str]],
    ) -> None:
        super().__init__(
            owner_id, hint="Run `/valorant matchup` to open your own.", timeout=600
        )
        self.played, self.names = played, names
        ranked = sorted(
            (p for p in played if p in names and played[p]),
            key=lambda p: (-len(played[p]), self.name(p).lower()),
        )[: MENU_SIZE * PLAYER_MENUS]
        self.player_pages = [
            ranked[i : i + MENU_SIZE] for i in range(0, len(ranked), MENU_SIZE)
        ]
        self.team: list[str] = []
        self.map: str | None = None
        self.agents: dict[str, str] = {}
        self.report: Report | None = None
        self.redraw()

    def name(self, puuid: str) -> str:
        name, tag = self.names.get(puuid, ("?", ""))
        return f"{name}#{tag}"

    @property
    def maps(self) -> list[str]:
        """Maps the picked players have saved games on (everyone's if none)."""
        who = self.team or list(self.played)
        games = (g.map for p in who for g in self.played.get(p, []))
        return matchup.most_common(games, MENU_SIZE)

    # ---------------- Drawing ----------------

    def draw(self) -> None:
        if self.report is not None:
            self.add_item(layout.card(*report_items(self.report, self.name)))
            self.add_item(layout.row(layout.button("Edit", self._edit, emoji="✏️")))
            return
        team = ", ".join(self.name(p) for p in self.team) or "nobody yet"
        items: list[discord.ui.Item] = [
            layout.heading(TITLE),
            layout.text(
                f"**Players** {team}\n"
                f"-# Pick up to {MAX_TEAM} players, the map and agents, then "
                "Show report."
            ),
        ]
        items += [
            layout.row(self._player_menu(i, page))
            for i, page in enumerate(self.player_pages)
        ]
        if self.maps:
            items.append(layout.row(self._map_menu()))
        items += [layout.row(self._agent_menu(p)) for p in self.team]
        items.append(layout.small(ROUGH))
        self.add_item(layout.card(*items))
        show = self._show_report if self.team else None  # greyed with nobody picked
        self.add_item(
            layout.row(
                layout.button(
                    "Show report", show, emoji="📊",
                    style=discord.ButtonStyle.primary,
                ),
                layout.button("Clear", self._clear),
            )
        )  # fmt: skip

    def _player_menu(self, number: int, page: list[str]) -> discord.ui.Select:
        first, last = number * MENU_SIZE + 1, number * MENU_SIZE + len(page)
        which = f" ({first}-{last})" if len(self.player_pages) > 1 else ""
        menu = discord.ui.Select(
            placeholder=f"Players{which}, most saved games first",
            min_values=0,
            max_values=min(MAX_TEAM, len(page)),
            options=[
                discord.SelectOption(
                    label=self.name(p), value=p, default=p in self.team,
                    description=embeds.plural(len(self.played[p]), "saved game"),
                )
                for p in page
            ],
        )  # fmt: skip

        async def pick(interaction: discord.Interaction) -> None:
            picked = [v for v in interaction.data["values"] if v in page]
            kept = [p for p in self.team if p not in page]  # from the other menu
            self.team = [*kept, *picked][:MAX_TEAM]
            self.agents = {p: a for p, a in self.agents.items() if p in self.team}
            if self.map not in self.maps:
                self.map = None
            await self.show(interaction)

        menu.callback = pick
        return menu

    def _map_menu(self) -> discord.ui.Select:
        menu = discord.ui.Select(
            placeholder="Map",
            options=[
                discord.SelectOption(label=m, value=m, default=m == self.map)
                for m in self.maps
            ],
        )
        menu.callback = self._pick_map
        return menu

    def _agent_menu(self, puuid: str) -> discord.ui.Select:
        picked = self.agents.get(puuid)
        agents = matchup.most_common((g.agent for g in self.played.get(puuid, [])), 24)
        # Faces for the most played (and the picked one) within the budget
        faces = EMOJI_BUDGET // max(len(self.team), 1) - 1  # one kept for the pick
        options = [
            discord.SelectOption(
                label=f"{self.name(puuid)}: any agent", value=ANY, default=picked is None
            )
        ] + [
            discord.SelectOption(
                label=f"{self.name(puuid)}: {a}", value=a, default=a == picked,
                emoji=as_emoji(icons.agent(a)) if n < faces or a == picked else None,
            )
            for n, a in enumerate(agents)
        ]  # fmt: skip
        menu = discord.ui.Select(
            placeholder=f"{self.name(puuid)}'s agent", options=options
        )

        async def pick(interaction: discord.Interaction) -> None:
            value = interaction.data["values"][0]
            if value == ANY:
                self.agents.pop(puuid, None)
            else:
                self.agents[puuid] = value
            await self.show(interaction)

        menu.callback = pick
        return menu

    # ---------------- Clicks ----------------

    async def _pick_map(self, interaction: discord.Interaction) -> None:
        self.map = interaction.data["values"][0]
        await self.show(interaction)

    async def _show_report(self, interaction: discord.Interaction) -> None:
        # Only the lineup's games: a few ms, so no thread.
        self.report = matchup.report(self.team, self.played, self.map, self.agents)
        await self.show(interaction)

    async def _edit(self, interaction: discord.Interaction) -> None:
        self.report = None
        await self.show(interaction)

    async def _clear(self, interaction: discord.Interaction) -> None:
        self.team, self.map, self.agents = [], None, {}
        await self.show(interaction)


SOURCE = {  # what each player's prediction rate came from
    matchup.AGENT_ON_MAP: "{agent} on {map}",
    matchup.MAP_AND_AGENT: "{map} and {agent}",
    matchup.MAP: "{map}",
    matchup.AGENT: "{agent}",
    matchup.OVERALL: "all games",
}


def prediction_items(report: Report, name) -> list[discord.ui.Item]:
    """The prediction: the win chance, how often it was right, and what
    each player counted as."""
    if report.estimate is None:
        return []
    counts = []
    for p in report.players:
        found = matchup.rate_of(p)
        if found is None:
            continue
        rate, source = found
        where = SOURCE[source].format(agent=p.agent, map=report.map)
        counts.append(f"{name(p.puuid)}: {rate:.0%} ({where})")
    return [
        layout.block(
            "🔮 Prediction",
            f"Win chance: **{report.estimate}%**\n"
            f"Right on past games: **{matchup.ESTIMATE_RIGHT}%**",
        ),
        layout.small("Each player's closest record, averaged: " + " · ".join(counts)),
        layout.divider(),
    ]


def report_items(report: Report, name) -> list[discord.ui.Item]:
    """The report card: the prediction, each player's records, then the
    team's together. Only lines for what was picked."""
    where = f" • {report.map}" if report.map else ""
    items: list[discord.ui.Item] = [layout.heading(f"{TITLE}{where}")]
    items += prediction_items(report, name)
    for p in report.players:
        lines = [f"Overall {record_text(p.overall)} · lately {record_text(p.recent)}"]
        if p.on_map is not None:
            lines.append(f"{report.map}: {record_text(p.on_map)}")
        if p.on_agent is not None:
            agent = labelled(icons.agent(p.agent), p.agent)
            text = f"{agent}: {record_text(p.on_agent)}"
            if p.agent_on_map is not None and p.agent_on_map.games:
                text += f" · on {report.map} {record_text(p.agent_on_map)}"
            lines.append(text)
        if p.best_here is not None and p.best_here[0] != p.agent:
            agent, r = p.best_here
            lines.append(
                f"Best here: {labelled(icons.agent(agent), agent)} {record_text(r)}"
            )
        if not p.overall.games:
            lines = ["No saved games yet."]
        items.append(layout.block(f"📋 {name(p.puuid)}", "\n".join(lines)))
    first = name(report.players[0].puuid)
    together = [f"{first} with {name(m)}: {record_text(r)}" for m, r in report.together]
    if report.all_together is not None:
        together.append(f"All of you: {record_text(report.all_together)}")
    if report.best_map and report.worst_map:
        who = "together" if report.together else f"for {first}"
        (bm, br), (wm, wr) = report.best_map, report.worst_map
        together.append(
            f"Best map {who}: {bm} {record_text(br)} · worst: {wm} {record_text(wr)}"
        )
    if together:
        items += [layout.divider(), layout.block("🤝 Together", "\n".join(together))]
    items.append(
        layout.small(
            f"Together counts {first}'s "
            f"{embeds.plural(report.games_read, 'saved game')}. {ROUGH}"
            if report.together
            else f"From {embeds.plural(report.games_read, 'saved game')} for "
            f"{first}. {ROUGH}"
        )
    )
    return items
