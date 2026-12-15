"""The heist lobby (join button and bet form) and the results."""

import random
from collections.abc import Callable
from datetime import datetime

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Icon, money
from butterbot.core.replies import refuse
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import refuse_economy_error
from butterbot.features.heist import rules
from butterbot.features.heist.service import Heist, HeistResult, HeistService


def lobby_embed(
    heist: Heist, starts_at: datetime, *, started: bool = False
) -> discord.Embed:
    crew = [f"<@{user_id}> • {money(bet)}" for user_id, (_, bet) in heist.bets.items()]
    pot = sum(bet for _, bet in heist.bets.values())
    counted = rules.crew_size([bet for _, bet in heist.bets.values()])
    chance = rules.win_chance(counted)
    if started:
        embed = embeds.warning(
            f"{Icon.HEIST} The heist is underway!",
            description="💥 No more joining. Results incoming...",
        )
    else:
        embed = embeds.info(
            f"{Icon.HEIST} A heist is being planned!",
            description=(
                f"Press **Join heist** and name your bet.\n"
                f"{Icon.TIME} Starts {embeds.relative(starts_at)}\n"
                f"-# 💡 Each crew member betting {money(rules.CREW_MIN_BET)}+ "
                f"raises everyone's escape chance by {rules.PER_CREW:.0%} "
                f"(up to {rules.MAX_CHANCE:.0%}). Winners double their bet; "
                "the rest lose it."
            ),
        )
    embed.add_field(
        name=f"👥 Crew ({len(crew)})",
        value="\n".join(crew) or "Nobody yet. Be the first!",
        inline=True,
    )
    embed.add_field(name=f"{Icon.WALLET} Total pot", value=money(pot), inline=True)
    embed.add_field(
        name="🎯 Escape chance",
        value=f"**{chance:.0%}** each\nWinners double their bet",
        inline=True,
    )
    embed.set_footer(
        text=f"Each crew member betting {rules.CREW_MIN_BET:,}+ adds "
        f"{rules.PER_CREW:.0%}, up to {rules.MAX_CHANCE:.0%}. "
        "Everyone rolls on their own."
    )
    return embed


def results_embed(results: list[HeistResult], rng: random.Random) -> discord.Embed:
    winners = [r for r in results if r.won]
    losers = [r for r in results if not r.won]
    if winners:
        embed = embeds.success(f"{Icon.HEIST} Heist complete!")
    else:
        embed = embeds.failure(
            f"{Icon.HEIST} Heist failed!", description="Nobody made it out..."
        )
    if winners:
        embed.add_field(
            name=f"{Icon.WIN} Escaped ({len(winners)})",
            value="\n".join(
                f"<@{r.user_id}> **+{money(r.bet)}**\n-# {rng.choice(rules.WIN_MESSAGES)}"
                for r in winners
            ),
            inline=False,
        )
    if losers:
        embed.add_field(
            name=f"🚔 Caught ({len(losers)})",
            value="\n".join(
                f"<@{r.user_id}> **−{money(r.bet)}**\n-# {rng.choice(rules.LOSE_MESSAGES)}"
                for r in losers
            ),
            inline=False,
        )
    won = sum(r.bet for r in winners)
    lost = sum(r.bet for r in losers)
    embed.set_footer(text=f"Paid out {money(won)} • Lost {money(lost)}")
    return embed


class HeistView(discord.ui.View):
    def __init__(
        self,
        service: HeistService,
        heist: Heist,
        starts_at: datetime,
        busy: Callable[[int], str | None] | None = None,
    ) -> None:
        super().__init__(timeout=None)
        self.service = service
        self.heist = heist
        self.starts_at = starts_at
        # Returns why a player can't join right now (e.g. mid-blackjack), or None.
        self.busy = busy or (lambda _user_id: None)

    @discord.ui.button(label="Join heist", emoji="💰", style=discord.ButtonStyle.green)
    async def join_button(self, interaction: discord.Interaction, button) -> None:
        reason = self.busy(interaction.user.id)
        if reason:
            await refuse(interaction, reason)
            return
        try:
            self.service.check_can_join(self.heist, interaction.user.id)
        except EconomyError as e:
            await refuse(interaction, e.message)
            return
        wallet = await self.service.repo.economy.wallet(interaction.user.id)
        await interaction.response.send_modal(HeistBetModal(self, wallet))

    def close(self) -> None:
        for child in self.children:
            child.disabled = True
        self.stop()


def crew_line(heist: Heist) -> str:
    """The lobby so far, at the top of the bet form."""
    bets = [bet for _, bet in heist.bets.values()]
    chance = rules.win_chance(rules.crew_size(bets))
    return (
        f"👥 Crew **{len(bets)}** • {Icon.WALLET} Pot **{money(sum(bets))}** • "
        f"🎯 Escape chance **{chance:.0%}**\n"
        "-# Winners double their bet; the rest lose it."
    )


class HeistBetModal(discord.ui.Modal, title="Your heist bet"):
    def __init__(self, lobby: HeistView, wallet: int) -> None:
        super().__init__()
        self.lobby = lobby
        self.add_item(discord.ui.TextDisplay(crew_line(lobby.heist)))
        self.bet_input = discord.ui.TextInput(
            placeholder="e.g. 5000, 5,000 or 5k", required=True, max_length=10
        )
        self.add_item(
            discord.ui.Label(
                text="Bet amount",
                description=(
                    f"In your wallet: {money(wallet)} • Bet "
                    f"{money(rules.CREW_MIN_BET)}+ to add {rules.PER_CREW:.0%} "
                    "for everyone"
                ),
                component=self.bet_input,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        lobby = self.lobby
        try:
            bet = await lobby.service.join(
                lobby.heist, interaction.user.id, self.bet_input.value
            )
        except EconomyError as e:
            await refuse_economy_error(lobby.service.repo.economy, interaction, e)
            return
        # Refresh the lobby so everyone sees the new crew member and pot.
        await interaction.response.edit_message(
            embed=lobby_embed(lobby.heist, lobby.starts_at), view=lobby
        )
        await interaction.followup.send(
            embed=embeds.success(
                "Joined the heist",
                description=f"{interaction.user.mention} is in for **{money(bet)}**!",
            )
        )

    async def on_error(
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        if not interaction.response.is_done():
            await refuse(interaction, "Something went wrong joining the heist.")
