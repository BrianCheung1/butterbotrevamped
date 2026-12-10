"""/steal: rob a player, or see who is protected. Money moves through StealService."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.embeds import error_embed
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import refusal_embed
from butterbot.features.steal.panel import StealPanel
from butterbot.features.steal.service import StealService
from butterbot.features.steal.views import (
    ProtectedButton,
    steal_embed,
)

IN_BLACKJACK = "You're in a Blackjack game! Finish that first."


class Steal(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: StealService = bot.steal

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        original = getattr(error, "original", error)
        if not isinstance(original, EconomyError):
            return
        interaction.extras["error_handled"] = True
        embed = await refusal_embed(
            self.bot.economy.repo, interaction.user.id, original
        )
        if interaction.response.is_done():
            await interaction.edit_original_response(content=None, embed=embed)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _refuse(self, interaction: discord.Interaction, message: str) -> None:
        await interaction.response.send_message(
            embed=error_embed(message), ephemeral=True
        )

    @app_commands.command(
        name="steal", description="Rob a player, or see the odds and who you can rob"
    )
    @app_commands.describe(
        player="Who to rob; leave empty for odds, targets and who is protected"
    )
    @app_commands.guild_only()
    async def steal(
        self, interaction: discord.Interaction, player: discord.User | None = None
    ) -> None:
        if player is None:
            await self._protected(interaction)
            return
        thief_id = interaction.user.id
        if player.id == thief_id:
            return await self._refuse(interaction, "You can't steal from yourself!")
        if player.bot:
            return await self._refuse(interaction, "You can't steal from bots!")
        if thief_id in self.bot.active_blackjack_players:
            return await self._refuse(interaction, IN_BLACKJACK)
        if player.id in self.bot.active_blackjack_players:
            return await self._refuse(
                interaction, f"{player.mention} is in a Blackjack game right now."
            )

        # Checked before deferring so these messages stay private; steal()
        # checks them again inside its transaction.
        await self.service.check_cooldowns(thief_id, player.id)
        await self.service.check_balances(thief_id, player.id)
        await interaction.response.defer()
        outcome = await self.service.steal(thief_id, player.id)
        view = ProtectedButton(self.service)
        view.message = await interaction.edit_original_response(
            embed=steal_embed(interaction.user, player, outcome), view=view
        )

    async def _protected(self, interaction: discord.Interaction) -> None:
        """No player chosen: open the panel (private to the thief)."""
        panel = StealPanel(
            self.service,
            interaction.guild,
            interaction.user,
            busy=lambda user_id: user_id in self.bot.active_blackjack_players,
        )
        await panel.refresh()
        await interaction.response.send_message(
            embed=panel.embed(), view=panel, ephemeral=True
        )


async def setup(bot) -> None:
    await bot.add_cog(Steal(bot))
