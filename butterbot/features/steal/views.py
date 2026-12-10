"""Embeds for /steal, and the list of protected players."""

from datetime import datetime

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Icon, money
from butterbot.core.pagination import PaginatedView
from butterbot.features.steal.config import FAIL_PENALTY, MIN_BALANCE_TO_STEAL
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
        embed = embeds.failure(
            "🚨 Caught red-handed!",
            description=(
                f"{target.mention} caught you. You paid them **{money(outcome.amount)}** "
                f"({FAIL_PENALTY:g}× what you tried to take)."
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
        super().__init__(rows, interaction, owner_hint="Run `/steal` to see the list.")

    def generate_embed(self) -> discord.Embed:
        start = self.page * self.entries_per_page
        lines = [
            f"{i + 1}. {member.mention} • safe until "
            f"{discord.utils.format_dt(ready, style='R')}"
            for i, (member, ready) in enumerate(
                self.data[start : start + self.entries_per_page], start=start
            )
        ]
        anyone = (
            f"Anyone else with {money(MIN_BALANCE_TO_STEAL)}+ in their wallet "
            "can be robbed with `/steal player:`."
        )
        if lines:
            about = "Robbed recently, so they can't be stolen from yet.\n-# " + anyone
            body = about + "\n\n" + "\n".join(lines)
        else:
            body = "Nobody is protected right now.\n-# " + anyone
        return embeds.info(
            "🛡️ Protected players",
            description=body,
            footer=f"Page {self.page + 1}/{self.max_page + 1}",
        )


async def protected_rows(service, guild: discord.Guild) -> list:
    """(member, safe until) for this server's protected players."""
    return [
        (member, ready)
        for user_id, ready in await service.protected()
        if (member := guild.get_member(user_id)) and not member.bot
    ]


class ProtectedButton(discord.ui.View):
    """A 🛡️ Protected players button under a steal result."""

    def __init__(self, service) -> None:
        super().__init__(timeout=300)
        self.service = service
        self.message: discord.Message | None = None

    @discord.ui.button(label="Protected players", emoji="🛡️")
    async def show(self, interaction: discord.Interaction, button) -> None:
        rows = await protected_rows(self.service, interaction.guild)
        view = StealStatusView(rows, interaction)
        await interaction.response.send_message(
            embed=view.generate_embed(), view=view, ephemeral=True
        )

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass
