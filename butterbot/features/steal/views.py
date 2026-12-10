"""Embeds for /steal user and /steal status."""

from datetime import datetime

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Icon, money
from butterbot.core.pagination import PaginatedView
from butterbot.features.steal.repository import StealOutcome


def steal_embed(
    thief: discord.abc.User, target: discord.abc.User, outcome: StealOutcome
) -> discord.Embed:
    if outcome.success:
        percent = outcome.amount / outcome.target_balance * 100
        embed = embeds.success(
            f"{Icon.STEAL} Clean getaway!",
            description=(
                f"You stole **{money(outcome.amount)}** from {target.mention} "
                f"({percent:.1f}% of their wallet)."
            ),
            user=thief,
        )
    else:
        percent = (
            outcome.amount / outcome.thief_balance * 100 if outcome.thief_balance else 0
        )
        embed = embeds.failure(
            "🚨 Caught red-handed!",
            description=(
                f"{target.mention} caught you and took **{money(outcome.amount)}** "
                f"({percent:.1f}% of your wallet)."
            ),
            user=thief,
        )
    embed.add_field(
        name=f"{Icon.WALLET} Your wallet",
        value=embeds.wallet_line(outcome.thief_after, outcome.thief_balance),
        inline=True,
    )
    embed.add_field(
        name=f"{Icon.WALLET} {target.display_name}'s wallet",
        value=embeds.wallet_line(outcome.target_after, outcome.target_balance),
        inline=True,
    )
    embed.add_field(
        name="🎯 Odds",
        value=f"{outcome.base_rate:.1%} → **{outcome.final_rate:.1%}**",
        inline=True,
    )
    if outcome.next_steal_at:
        embed.add_field(
            name=f"{Icon.TIME} Steal again",
            value=embeds.relative(outcome.next_steal_at),
            inline=True,
        )
    if outcome.protected_until:
        embed.add_field(
            name=f"🛡️ {target.display_name} is safe",
            value=f"until {embeds.relative(outcome.protected_until)}",
            inline=True,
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
