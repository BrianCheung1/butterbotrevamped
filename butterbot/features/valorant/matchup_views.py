"""/valorant matchup: a panel to pick a lineup (you, teammates, the map,
agents) with menus instead of typed names, then its records."""

import discord

from butterbot.core import embeds, layout
from butterbot.core.app_emojis import as_emoji, labelled
from butterbot.core.layout import OwnedLayout
from butterbot.features.valorant import icons
from butterbot.features.valorant.rules import matchup
from butterbot.features.valorant.rules.matchup import MAX_TEAM, Played, Record, Report

ANY = "any"  # the agent menu's "Any agent"
TITLE = "🗺️ Matchup"
ROUGH = "The estimate is rough: Competitive games are matched close to 50/50."


def record_text(r: Record) -> str:
    """'**14W-6L** 70%', marked when there are few games."""
    if not r.games:
        return "no games"
    text = f"**{embeds.record(r.wins, r.losses, r.draws)}** {r.rate:.0%}"
    return f"{text} (few games)" if r.few else text


class MatchupPanel(OwnedLayout):
    """Pick the lineup, then Show report. The caller is always on the team;
    menus list only players, maps and agents that have saved games."""

    def __init__(
        self,
        owner_id: int,
        me: str,
        played: dict[str, list[Played]],
        names: dict[str, tuple[str, str]],
    ) -> None:
        super().__init__(
            owner_id, hint="Run `/valorant matchup` to open your own.", timeout=600
        )
        self.me, self.played, self.names = me, played, names
        mine = played.get(me, [])
        self.partners = [p for p in matchup.partners(mine) if p in names]
        self.maps = matchup.most_common((g.map for g in mine), 25)
        self.team: list[str] = [me]
        self.map: str | None = None
        self.agents: dict[str, str] = {}
        self.report: Report | None = None
        self.redraw()

    def name(self, puuid: str) -> str:
        name, tag = self.names.get(puuid, ("?", ""))
        return f"{name}#{tag}"

    # ---------------- Drawing ----------------

    def draw(self) -> None:
        if self.report is not None:
            self.add_item(layout.card(*report_items(self.report, self.name)))
            self.add_item(layout.row(layout.button("Edit", self._edit, emoji="✏️")))
            return
        items: list[discord.ui.Item] = [
            layout.heading(TITLE),
            layout.text(
                "**Your team** "
                + ", ".join(self.name(p) for p in self.team)
                + "\n-# Pick teammates, the map and agents, then Show report."
            ),
        ]
        if self.partners:
            items.append(layout.row(self._team_menu()))
        else:
            items.append(layout.small("No saved games with other tracked players yet."))
        if self.maps:
            items.append(layout.row(self._map_menu()))
        items += [layout.row(self._agent_menu(p)) for p in self.team]
        items.append(layout.small(ROUGH))
        self.add_item(layout.card(*items))
        self.add_item(
            layout.row(
                layout.button(
                    "Show report", self._show_report, emoji="📊",
                    style=discord.ButtonStyle.primary,
                ),
                layout.button("Clear", self._clear),
            )
        )  # fmt: skip

    def _team_menu(self) -> discord.ui.Select:
        chosen = set(self.team[1:])
        menu = discord.ui.Select(
            placeholder="Add teammates (saved players you've played with)",
            min_values=0,
            max_values=min(MAX_TEAM - 1, len(self.partners)),
            options=[
                discord.SelectOption(
                    label=self.name(p), value=p, default=p in chosen,
                    description=f"{sum(p in g.mates for g in self.played.get(self.me, []))} games together",
                )
                for p in self.partners
            ],
        )  # fmt: skip
        menu.callback = self._pick_team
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
        options = [
            discord.SelectOption(
                label=f"{self.name(puuid)}: any agent", value=ANY, default=picked is None
            )
        ] + [
            discord.SelectOption(
                label=f"{self.name(puuid)}: {a}", value=a, default=a == picked,
                emoji=as_emoji(icons.agent(a)),
            )
            for a in agents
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

    async def _pick_team(self, interaction: discord.Interaction) -> None:
        picked = [v for v in interaction.data["values"] if v in self.names]
        self.team = [self.me, *picked[: MAX_TEAM - 1]]
        self.agents = {p: a for p, a in self.agents.items() if p in self.team}
        await self.show(interaction)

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
        self.team, self.map, self.agents = [self.me], None, {}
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
            f"{embeds.progress_bar(report.estimate, 100)}\n"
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
    together = [f"With {name(m)}: {record_text(r)}" for m, r in report.together]
    if report.all_together is not None:
        together.append(f"All of you: {record_text(report.all_together)}")
    if report.best_map and report.worst_map:
        who = "together" if report.together else "you"
        (bm, br), (wm, wr) = report.best_map, report.worst_map
        together.append(
            f"Best map {who}: {bm} {record_text(br)} · worst: {wm} {record_text(wr)}"
        )
    if together:
        items += [layout.divider(), layout.block("🤝 Together", "\n".join(together))]
    items.append(
        layout.small(
            f"From {embeds.plural(report.games_read, 'saved game')} for "
            f"{name(report.players[0].puuid)}. {ROUGH}"
        )
    )
    return items


def not_tracked_text(name: str, tag: str) -> str:
    return (
        f"The bot has no saved games for **{name}#{tag}** yet. Run "
        "`/valorant stats` once and it starts saving them."
    )
