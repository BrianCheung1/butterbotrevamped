"""The heist lobby (join button and bet form) and the results."""

import random
from collections.abc import Callable
from datetime import datetime

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Color, Icon, money
from butterbot.core.replies import refuse
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import refuse_economy_error
from butterbot.features.economy.views import FORM_TIMEOUT
from butterbot.features.heist import rules
from butterbot.features.heist.service import Heist, HeistResult, HeistService


def lobby_items(heist: Heist, starts_at: datetime, started: bool) -> list:
    """The lobby card's items: who's in, the pot and the escape chance."""
    crew = [f"<@{user_id}> • {money(bet)}" for user_id, (_, bet) in heist.bets.items()]
    if started:
        top = [
            layout.heading(f"{Icon.HEIST} The heist is underway!"),
            layout.text("💥 No more joining. Results incoming…"),
        ]
    else:
        top = [
            layout.heading(f"{Icon.HEIST} A heist is being planned!"),
            layout.text(
                "Press **Join heist** and name your bet.\n"
                f"{Icon.TIME} Starts {embeds.relative(starts_at)}"
            ),
        ]
    return [
        *top,
        layout.divider(),
        layout.text(
            f"**👥 Crew ({len(crew)})**\n"
            + (
                "\n".join(crew)
                or ("Nobody joined." if started else "Nobody yet. Be the first!")
            )
        ),
        layout.text(
            f"{Icon.WALLET} Pot **{money(heist.pot)}** • "
            f"🎯 Escape chance **{heist.chance:.0%}** each"
        ),
        layout.small(
            f"Each crew member betting {money(rules.CREW_MIN_BET)}+ adds "
            f"{rules.PER_CREW:.0%}, up to {rules.MAX_CHANCE:.0%}. Everyone rolls "
            "on their own: winners double their bet, the rest lose it."
        ),
    ]


def results_card(results: list[HeistResult], rng: random.Random) -> layout.Still:
    winners = [r for r in results if r.won]
    losers = [r for r in results if not r.won]
    if winners:
        items = [layout.heading(f"{Icon.HEIST} Heist complete!")]
    else:
        items = [
            layout.heading(f"{Icon.HEIST} Heist failed!"),
            layout.text("Nobody made it out…"),
        ]
    if winners:
        items.append(
            layout.text(
                f"**{Icon.WIN} Escaped ({len(winners)})**\n"
                + "\n".join(
                    f"<@{r.user_id}> **+{money(r.bet)}**\n"
                    f"-# {rng.choice(rules.WIN_MESSAGES)}"
                    for r in winners
                )
            )
        )
    if losers:
        if winners:
            items.append(layout.divider())
        items.append(
            layout.text(
                f"**🚔 Caught ({len(losers)})**\n"
                + "\n".join(
                    f"<@{r.user_id}> **−{money(r.bet)}**\n"
                    f"-# {rng.choice(rules.LOSE_MESSAGES)}"
                    for r in losers
                )
            )
        )
    won = sum(r.bet for r in winners)
    lost = sum(r.bet for r in losers)
    items.append(layout.small(f"Paid out {money(won)} • Lost {money(lost)}"))
    color = Color.SUCCESS if winners else Color.FAILURE
    return layout.Still(layout.card(*items, color=color))


class HeistView(layout.OwnedLayout):
    """The lobby: anyone can join until the countdown ends, then it shows the
    heist underway with Join greyed out."""

    def __init__(
        self,
        service: HeistService,
        heist: Heist,
        starts_at: datetime,
        busy: Callable[[int], str | None] | None = None,
    ) -> None:
        # Open to everyone; the timer only backs up the cog closing it.
        super().__init__(None, timeout=rules.COUNTDOWN + 60)
        self.service = service
        self.heist = heist
        self.starts_at = starts_at
        self.started = False
        # Returns why a player can't join right now (e.g. mid-blackjack), or None.
        self.busy = busy or (lambda _user_id: None)

    def draw(self) -> None:
        color = Color.WARNING if self.started else Color.INFO
        self.add_item(
            layout.card(
                *lobby_items(self.heist, self.starts_at, self.started), color=color
            )
        )
        join = layout.button(
            "Join heist",
            None if self.started else self._join,
            emoji="💰",
            style=discord.ButtonStyle.success,
        )
        self.add_item(layout.row(join))

    async def _join(self, interaction: discord.Interaction) -> None:
        reason = self.busy(interaction.user.id)
        if reason:
            await refuse(interaction, reason)
            return
        try:
            self.service.check_can_join(self.heist, interaction.user.id)
        except EconomyError as e:
            await refuse(interaction, e.message)
            return
        wallet = await self.service.wallet(interaction.user.id)
        await interaction.response.send_modal(HeistBetModal(self, wallet))

    async def begin(self) -> None:
        """The countdown ended: no more joining."""
        self.started = True
        self.stop()
        await self.update()


def crew_line(heist: Heist) -> str:
    """The lobby so far, at the top of the bet form."""
    return (
        f"👥 Crew **{len(heist.bets)}** • {Icon.WALLET} Pot **{money(heist.pot)}** • "
        f"🎯 Escape chance **{heist.chance:.0%}**\n"
        "-# Winners double their bet; the rest lose it."
    )


class HeistBetModal(discord.ui.Modal, title="Your heist bet"):
    def __init__(self, lobby: HeistView, wallet: int) -> None:
        super().__init__(timeout=FORM_TIMEOUT)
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
        await lobby.show(interaction)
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
