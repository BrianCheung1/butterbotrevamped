"""The heist join button, bet form and result message."""

import random

import discord

from butterbot.features.economy.errors import EconomyError, InsufficientFunds
from butterbot.features.heist import rules
from butterbot.features.heist.service import Heist, HeistResult, HeistService


def result_message(results: list[HeistResult], rng: random.Random) -> str:
    winners = [
        f"<@{r.user_id}> {rng.choice(rules.WIN_MESSAGES)} with **${r.bet * 2:,}**!"
        for r in results
        if r.won
    ]
    losers = [
        f"<@{r.user_id}> {rng.choice(rules.LOSE_MESSAGES)} and lost **${r.bet:,}**."
        for r in results
        if not r.won
    ]
    message = "💥 The heist is over!\n"
    if winners:
        message += f"🏆 Winners: {', '.join(winners)}\n"
    if losers:
        message += f"💀 Caught: {', '.join(losers)}\n"
    if not winners:
        message += "Nobody made it out alive..."
    return message


class HeistView(discord.ui.View):
    def __init__(self, service: HeistService, heist: Heist) -> None:
        super().__init__(timeout=None)
        self.service = service
        self.heist = heist

    @discord.ui.button(label="💰 Join Heist", style=discord.ButtonStyle.green)
    async def join_button(self, interaction: discord.Interaction, button) -> None:
        try:
            self.service.check_can_join(self.heist, interaction.user.id)
        except EconomyError as e:
            await interaction.response.send_message(e.message, ephemeral=True)
            return
        await interaction.response.send_modal(HeistBetModal(self.service, self.heist))

    def close(self) -> None:
        for child in self.children:
            child.disabled = True
        self.stop()


class HeistBetModal(discord.ui.Modal, title="Enter Your Heist Bet"):
    bet_input = discord.ui.TextInput(
        label="Bet Amount",
        placeholder="Enter your bet (e.g., 500)",
        required=True,
        max_length=10,
    )

    def __init__(self, service: HeistService, heist: Heist) -> None:
        super().__init__()
        self.service = service
        self.heist = heist

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            bet = await self.service.join(
                self.heist, interaction.user.id, self.bet_input.value
            )
        except InsufficientFunds as e:
            await interaction.response.send_message(
                f"❌ Not enough balance. {e.message}", ephemeral=True
            )
            return
        except EconomyError as e:
            await interaction.response.send_message(e.message, ephemeral=True)
            return
        await interaction.response.send_message(
            f"✅ {interaction.user.mention} joined the heist with **${bet:,}**!"
        )

    async def on_error(
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        if not interaction.response.is_done():
            await interaction.response.send_message(
                "❌ Something went wrong joining the heist.", ephemeral=True
            )
