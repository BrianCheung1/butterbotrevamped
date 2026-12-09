"""Embeds for /stats and /leaderboard."""

import discord

from butterbot.features.work.rules import tool_bonus, tool_display_name
from utils.formatting import format_number

GAMES = [("Rolls", "rolls"), ("Blackjacks", "blackjacks"), ("Slots", "slots")]


def game_stats_embed(user: discord.abc.User, stats: dict) -> discord.Embed:
    embed = discord.Embed(
        title=f"{user.display_name}'s Game Stats", color=discord.Color.teal()
    )
    for name, key in GAMES:
        embed.add_field(
            name=f"🎮 {name}",
            value=(
                f"**Won**: {stats.get(f'{key}_won', 0)} | "
                f"**Lost**: {stats.get(f'{key}_lost', 0)} | "
                f"**Played**: {stats.get(f'{key}_played', 0)}\n"
                f"**Winnings**: ${format_number(stats.get(f'{key}_total_won', 0))} | "
                f"**Losses**: ${format_number(stats.get(f'{key}_total_lost', 0))}"
            ),
            inline=False,
        )
    embed.set_footer(text="🧠 Keep grinding and improve your stats!")
    return embed


def _tool_line(label: str, tool: str | None) -> str:
    name = tool_display_name(tool) if tool else "None"
    return f"**{label}:** {name} - {tool_bonus(tool) * 100}% Bonus"


def work_stats_embed(
    user: discord.abc.User, stats: dict, equipped: dict
) -> discord.Embed:
    embed = discord.Embed(
        title=f"{user.display_name}'s Work Stats",
        color=getattr(user, "accent_color", None) or discord.Color.blue(),
    )
    for emoji, title, key, tool_label, tool_key in [
        ("⛏️", "Mining", "mining", "Pickaxe", "pickaxe"),
        ("🎣", "Fishing", "fishing", "Fishing Rod", "fishingrod"),
    ]:
        embed.add_field(
            name=f"{emoji} __{title} Stats__",
            value=(
                f"**Total {title} Clicks:** {stats.get(f'total_{key}', 0):,}\n"
                f"**Total Value Collected:** "
                f"${format_number(stats.get(f'total_{key}_value', 0))}\n"
                f"**Level:** {stats.get(f'{key}_level', 1)}\n"
                f"**XP:** {stats.get(f'{key}_xp', 0)}/"
                f"{stats.get(f'{key}_next_level_xp', 100)}\n"
                + _tool_line(tool_label, equipped.get(tool_key))
            ),
            inline=False,
        )
    return embed


def _line(i: int, name: str, kind: str, row: dict) -> str:
    if kind == "mining_level":
        return f"{i}. {name} - Level {row['mining_level']} (XP: {row['mining_xp']})"
    if kind == "fishing_level":
        return f"{i}. {name} - Level {row['fishing_level']} (XP: {row['fishing_xp']})"
    if kind == "balance":
        return f"{i}. {name} - ${format_number(row['balance'])}"
    return f"{i}. {name} - Bank ${format_number(row['bank_balance'])}"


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
        return discord.Embed(
            title=(
                f"{self.kind.replace('_', ' ').title()} Leaderboard "
                f"(Page {self.page + 1}/{self.max_page + 1})"
            ),
            description="\n".join(lines) + "\n" if lines else "No data available.",
            color=discord.Color.blue(),
        )

    def _update_buttons(self) -> None:
        self.prev_button.disabled = self.page == 0
        self.next_button.disabled = self.page >= self.max_page

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.owner is not None and interaction.user.id != self.owner.id:
            await interaction.response.send_message(
                "You're not allowed to use this leaderboard.", ephemeral=True
            )
            return False
        return True

    async def _turn(self, interaction: discord.Interaction, step: int) -> None:
        self.page = min(max(self.page + step, 0), self.max_page)
        self._update_buttons()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    @discord.ui.button(label="⬅ Previous", style=discord.ButtonStyle.gray)
    async def prev_button(self, interaction: discord.Interaction, button) -> None:
        await self._turn(interaction, -1)

    @discord.ui.button(label="➡ Next", style=discord.ButtonStyle.gray)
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
