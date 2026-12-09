"""Embeds for /stats and /leaderboard."""

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Icon, money, money_short, signed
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


class LeaderboardView(discord.ui.View):
    PER_PAGE = 10

    def __init__(
        self,
        rows: list[dict],
        kind: str,
        guild: discord.Guild | None,
        owner: discord.abc.User | None = None,  # None: anyone can page
        timeout: float = 300,
    ) -> None:
        super().__init__(timeout=timeout)
        self.rows = rows
        self.kind = kind
        self.guild = guild
        self.owner = owner
        self.page = 0
        self.max_page = (len(rows) - 1) // self.PER_PAGE if rows else 0
        self.message: discord.Message | None = None
        self._update_buttons()

    def _name(self, user_id: int) -> str:
        member = self.guild.get_member(user_id) if self.guild else None
        if member is None:
            return f"User {user_id}"
        return member.nick or member.name

    def embed(self) -> discord.Embed:
        start = self.page * self.PER_PAGE
        lines = [
            _line(i, self._name(row["user_id"]), self.kind, row)
            for i, row in enumerate(
                self.rows[start : start + self.PER_PAGE], start=start + 1
            )
        ]
        footer = f"Page {self.page + 1}/{self.max_page + 1}"
        if self.owner is not None:
            ranks = [
                i for i, r in enumerate(self.rows, 1) if r["user_id"] == self.owner.id
            ]
            footer += f" • Your rank: #{ranks[0]}" if ranks else " • You're not ranked"
        return embeds.info(
            LEADERBOARD_TITLES.get(self.kind, "Leaderboard"),
            description="\n".join(lines) if lines else "No data yet.",
            footer=footer,
        )

    def _update_buttons(self) -> None:
        self.prev_button.disabled = self.page == 0
        self.next_button.disabled = self.page >= self.max_page

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.owner is not None and interaction.user.id != self.owner.id:
            await interaction.response.send_message(
                embed=embeds.error_embed("Run /leaderboard to get your own."),
                ephemeral=True,
            )
            return False
        return True

    async def _turn(self, interaction: discord.Interaction, step: int) -> None:
        self.page = min(max(self.page + step, 0), self.max_page)
        self._update_buttons()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    @discord.ui.button(label="Previous", emoji="◀️", style=discord.ButtonStyle.gray)
    async def prev_button(self, interaction: discord.Interaction, button) -> None:
        await self._turn(interaction, -1)

    @discord.ui.button(label="Next", emoji="▶️", style=discord.ButtonStyle.gray)
    async def next_button(self, interaction: discord.Interaction, button) -> None:
        await self._turn(interaction, 1)

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass
