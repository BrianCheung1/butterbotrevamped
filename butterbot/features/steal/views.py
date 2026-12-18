"""Embeds for /steal, and the list of protected players."""

from datetime import datetime

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Icon, money
from butterbot.core.views import OwnedView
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
        value=f"**{outcome.chance:.0%}**",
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


PROTECTED_PER_PAGE = 10


def protected_line(member: discord.abc.User, ready: datetime) -> str:
    return f"{member.mention} • safe {embeds.relative(ready)}"


class ProtectedScreen(layout.PagedList):
    """Who can't be stolen from yet, and when they can be (private)."""

    def __init__(
        self, rows: list[tuple[discord.Member, datetime]], interaction
    ) -> None:
        super().__init__(
            interaction.user.id,
            rows,
            PROTECTED_PER_PAGE,
            hint="Run `/steal` to see the list.",
            origin=interaction,
            timeout=300,  # private: only editable for 15 minutes
        )

    def page_items(self, rows: list, start: int) -> list[discord.ui.Item]:
        lines = [
            f"{i}. {protected_line(member, ready)}"
            for i, (member, ready) in enumerate(rows, start + 1)
        ]
        anyone = (
            f"Anyone else with {money(MIN_BALANCE_TO_STEAL)}+ in their wallet "
            "can be robbed with `/steal user:`."
        )
        about = (
            "Robbed recently, so they can't be stolen from yet."
            if lines
            else "Nobody is protected right now."
        )
        items = [layout.heading("🛡️ Protected players"), layout.text(about)]
        if lines:
            items.append(layout.text("\n".join(lines)))
        items.append(self.footer(anyone))
        return items


async def protected_rows(service, guild: discord.Guild) -> list:
    """(member, safe until) for this server's protected players."""
    return [
        (member, ready)
        for user_id, ready in await service.protected()
        if (member := guild.get_member(user_id)) and not member.bot
    ]


class ProtectedButton(OwnedView):
    """A 🛡️ Protected players button under a steal result."""

    remove_on_timeout = True

    def __init__(self, service) -> None:
        super().__init__(None, timeout=300)
        self.service = service
        self.message: discord.Message | None = None

    @discord.ui.button(label="Protected players", emoji="🛡️")
    async def show(self, interaction: discord.Interaction, button) -> None:
        rows = await protected_rows(self.service, interaction.guild)
        await ProtectedScreen(rows, interaction).open(interaction, ephemeral=True)
