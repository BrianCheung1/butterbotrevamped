"""Embeds for /stats and /leaderboard."""

from collections.abc import Awaitable, Callable

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Icon, money, money_short, signed
from butterbot.core.pagination import PaginatedView
from butterbot.features.work.rules import tool_bonus, tool_display_name

GAMES = [
    (Icon.DICE, "Rolls", "rolls"),
    (Icon.CARDS, "Blackjack", "blackjacks"),
    (Icon.SLOTS, "Slots", "slots"),
]
WORK = [
    ("⛏️", "Mining", "mining", "pickaxe"),
    ("🎣", "Fishing", "fishing", "fishingrod"),
]
LEADERBOARD_TITLES = {
    "balance": f"{Icon.WALLET} Richest wallets",
    "bank_balance": f"{Icon.BANK} Biggest banks",
    "mining_level": "⛏️ Top miners",
    "fishing_level": "🎣 Top fishers",
}


def game_stats_embed(user: discord.abc.User, stats: dict) -> discord.Embed:
    embed = embeds.info(f"{Icon.STATS} Game stats", user=user)
    total_net = 0
    for icon, name, key in GAMES:
        won, lost = stats.get(f"{key}_won", 0), stats.get(f"{key}_lost", 0)
        played = stats.get(f"{key}_played", 0)
        winnings = stats.get(f"{key}_total_won", 0)
        losses = stats.get(f"{key}_total_lost", 0)
        net = winnings - losses
        total_net += net
        rate = f"{won / played:.0%}" if played else "–"
        embed.add_field(
            name=f"{icon} {name}",
            value=(
                f"**{played:,}** played • {rate} wins\n"
                f"{won:,}W / {lost:,}L\n"
                f"Won {money_short(winnings)} • Lost {money_short(losses)}\n"
                f"Net **{signed(net)}**"
            ),
            inline=True,
        )
    embed.set_footer(text=f"Overall net: {signed(total_net)}")
    return embed


def work_stats_embed(
    user: discord.abc.User, stats: dict, equipped: dict
) -> discord.Embed:
    embed = embeds.info(f"{Icon.STATS} Work stats", user=user)
    for emoji, title, key, tool_key in WORK:
        level = stats.get(f"{key}_level", 1)
        xp = stats.get(f"{key}_xp", 0)
        next_xp = stats.get(f"{key}_next_level_xp", 100)
        tool = equipped.get(tool_key)
        tool_text = (
            f"{tool_display_name(tool)} (+{int(tool_bonus(tool) * 100)}%)"
            if tool
            else "None"
        )
        embed.add_field(
            name=f"{emoji} {title} • Level {level}",
            value=(
                f"`{embeds.progress_bar(xp, next_xp)}`\n"
                f"{xp:,} / {next_xp:,} XP\n"
                f"Trips: **{stats.get(f'total_{key}', 0):,}**\n"
                f"Earned: **{money(stats.get(f'total_{key}_value', 0))}**\n"
                f"{Icon.TOOL} {tool_text}"
            ),
            inline=True,
        )
    return embed


def _rank(i: int) -> str:
    return Icon.MEDALS[i - 1] if i <= len(Icon.MEDALS) else f"`#{i:<2}`"


def _value(kind: str, row: dict) -> str:
    if kind == "mining_level":
        return f"Level **{row['mining_level']}** • {row['mining_xp']:,} XP"
    if kind == "fishing_level":
        return f"Level **{row['fishing_level']}** • {row['fishing_xp']:,} XP"
    if kind == "balance":
        return f"**{money(row['balance'])}**"
    return f"**{money(row['bank_balance'])}**"


def _line(i: int, name: str, kind: str, row: dict) -> str:
    return f"{_rank(i)} {name} — {_value(kind, row)}"


BOARD_CHOICES = {
    "balance": ("Balance", Icon.WALLET),
    "bank_balance": ("Bank balance", Icon.BANK),
    "mining_level": ("Mining level", "⛏️"),
    "fishing_level": ("Fishing level", "🎣"),
}


class LeaderboardView(PaginatedView):
    """One leaderboard at a time, with a dropdown to switch boards."""

    PER_PAGE = 10

    def __init__(
        self,
        rows: list[dict],
        kind: str,
        guild: discord.Guild | None,
        load: Callable[[str], Awaitable[list[dict]]],
        interaction: discord.Interaction | None = None,  # None: anyone can use it
        timeout: float = 300,
    ) -> None:
        super().__init__(
            rows,
            interaction,
            entries_per_page=self.PER_PAGE,
            timeout=timeout,
            owner_hint="Run `/leaderboard` to get your own.",
        )
        self.kind = kind
        self.guild = guild
        self.load = load
        self.viewer_id = interaction.user.id if interaction else None
        select = discord.ui.Select(
            placeholder="Switch leaderboard",
            options=[
                discord.SelectOption(
                    label=label, value=key, emoji=emoji, default=key == kind
                )
                for key, (label, emoji) in BOARD_CHOICES.items()
            ],
            row=0,
        )
        select.callback = self._switch
        self.board_select = select
        self.add_item(select)

    @property
    def rows(self) -> list[dict]:
        return self.data

    def _name(self, user_id: int) -> str:
        member = self.guild.get_member(user_id) if self.guild else None
        if member is None:
            return "*someone who left*"
        return member.display_name

    def generate_embed(self) -> discord.Embed:
        start = self.page * self.PER_PAGE
        lines = [
            _line(i, self._name(row["user_id"]), self.kind, row)
            for i, row in enumerate(
                self.rows[start : start + self.PER_PAGE], start=start + 1
            )
        ]
        footer = f"Page {self.page + 1}/{self.max_page + 1} • {len(self.rows)} players"
        if self.viewer_id is not None:
            ranks = [
                i for i, r in enumerate(self.rows, 1) if r["user_id"] == self.viewer_id
            ]
            footer += f" • Your rank: #{ranks[0]}" if ranks else " • You're not ranked"
        return embeds.info(
            LEADERBOARD_TITLES.get(self.kind, "Leaderboard"),
            description="\n".join(lines) if lines else "No data yet.",
            footer=footer,
        )

    async def _switch(self, interaction: discord.Interaction) -> None:
        if not await self._allowed(interaction):
            return
        self.kind = interaction.data["values"][0]
        for option in self.board_select.options:
            option.default = option.value == self.kind
        self.set_data(await self.load(self.kind))
        await interaction.response.edit_message(embed=self.generate_embed(), view=self)


class StatsView(discord.ui.View):
    """Games / Work buttons on a /stats message."""

    def __init__(
        self,
        owner_id: int,
        show: str,
        build: Callable[[str], Awaitable[discord.Embed]],
    ) -> None:
        super().__init__(timeout=300)
        self.owner_id, self.show, self.build = owner_id, show, build
        self.message: discord.Message | None = None
        self._sync()

    def _sync(self) -> None:
        self.games_button.disabled = self.show == "game"
        self.work_button.disabled = self.show == "work"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            embed=embeds.error_embed("Run `/stats` to look for yourself."),
            ephemeral=True,
        )
        return False

    async def _flip(self, interaction: discord.Interaction, show: str) -> None:
        self.show = show
        self._sync()
        await interaction.response.edit_message(embed=await self.build(show), view=self)

    @discord.ui.button(
        label="Games", emoji=Icon.DICE, style=discord.ButtonStyle.primary
    )
    async def games_button(self, interaction: discord.Interaction, button) -> None:
        await self._flip(interaction, "game")

    @discord.ui.button(label="Work", emoji="⛏️", style=discord.ButtonStyle.primary)
    async def work_button(self, interaction: discord.Interaction, button) -> None:
        await self._flip(interaction, "work")

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass
