"""/steal user and /steal status. Money moves through StealService."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.embeds import error_embed
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import refusal_embed
from butterbot.features.steal.service import StealService
from butterbot.features.steal.views import StealStatusView, steal_embed

IN_BLACKJACK = "You're in a Blackjack game! Finish that first."


class Steal(commands.Cog):
    group = app_commands.Group(name="steal", description="Rob other players")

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

    @group.command(name="user", description="Steal from another user")
    async def steal(self, interaction: discord.Interaction, user: discord.User) -> None:
        thief_id = interaction.user.id
        if user.id == thief_id:
            return await self._refuse(interaction, "You can't steal from yourself!")
        if user.bot:
            return await self._refuse(interaction, "You can't steal from bots!")
        if thief_id in self.bot.active_blackjack_players:
            return await self._refuse(interaction, IN_BLACKJACK)
        if user.id in self.bot.active_blackjack_players:
            return await self._refuse(
                interaction, "Target is currently in a Blackjack game!"
            )

        # Checked before deferring so these messages stay private; steal()
        # checks them again inside its transaction.
        await self.service.check_cooldowns(thief_id, user.id)
        await self.service.check_balances(thief_id, user.id)
        await interaction.response.defer()
        outcome = await self.service.steal(thief_id, user.id)
        await interaction.edit_original_response(
            embed=steal_embed(interaction.user, user, outcome)
        )

    @group.command(name="status", description="See who is protected from stealing")
    async def steal_status(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await self._refuse(interaction, "This only works in a server.")
        await interaction.response.defer()
        rows = [
            (member, ready)
            for user_id, ready in await self.service.protected()
            if (member := interaction.guild.get_member(user_id)) and not member.bot
        ]
        view = StealStatusView(rows, interaction)
        await interaction.followup.send(embed=view.generate_embed(), view=view)


async def setup(bot) -> None:
    await bot.add_cog(Steal(bot))
