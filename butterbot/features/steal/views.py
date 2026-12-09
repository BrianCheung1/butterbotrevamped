"""Embeds for /steal and /steal-status."""

from datetime import datetime

import discord

from butterbot.features.steal.repository import StealOutcome
from utils.formatting import format_number
from utils.pagination import PaginatedView


def steal_embed(target: discord.abc.User, outcome: StealOutcome) -> discord.Embed:
    if outcome.success:
        percent = outcome.amount / outcome.target_balance * 100
        embed = discord.Embed(
            title="💰 Theft Success!",
            description=(
                f"You stole **${format_number(outcome.amount)}** from {target.mention}!\n"
                f"({percent:.2f}% of their balance)"
            ),
            color=discord.Color.green(),
        )
    else:
        percent = (
            outcome.amount / outcome.thief_balance * 100 if outcome.thief_balance else 0
        )
        embed = discord.Embed(
            title="🚨 Theft Failed!",
            description=(
                f"You got caught stealing from {target.mention}!\n"
                f"You lost **${format_number(outcome.amount)}** ({percent:.2f}%)"
            ),
            color=discord.Color.red(),
        )
    embed.set_footer(
        text=(
            f"Base rate: {round(outcome.base_rate * 100, 1)}% → "
            f"Final: {round(outcome.final_rate * 100, 1)}%"
        )
    )
    return embed


class StealStatusView(PaginatedView):
    """Who can't be stolen from yet, and when they can be."""

    def __init__(
        self, rows: list[tuple[discord.Member, datetime]], interaction
    ) -> None:
        super().__init__(rows, interaction)

    def generate_embed(self) -> discord.Embed:
        start = self.page * self.entries_per_page
        lines = []
        for i, (member, ready) in enumerate(
            self.data[start : start + self.entries_per_page], start=start
        ):
            relative = discord.utils.format_dt(ready, style="R")
            absolute = discord.utils.format_dt(ready, style="F")
            lines.append(
                f"{i + 1}. {member.mention} can be stolen from {relative} ({absolute})."
            )
        return discord.Embed(
            title=f"🕒 Steal Cooldowns (Page {self.page + 1}/{self.max_page + 1})",
            description="\n".join(lines) or "No active cooldowns.",
            color=discord.Color.orange(),
        )
