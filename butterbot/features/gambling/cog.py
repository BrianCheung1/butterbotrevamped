"""/roll, /slots and /blackjack. Money moves through GamblingService."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.embeds import error_embed
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.rules import PERCENTS
from butterbot.features.gambling.service import GamblingService
from butterbot.features.gambling.views import (
    BlackjackView,
    PlayAgainView,
    blackjack_progress_embed,
    blackjack_result_embed,
    roll_embed,
    slots_embed,
    slots_paytable_embed,
)

PERCENT_CHOICES = [app_commands.Choice(name=p, value=p) for p in PERCENTS]
IN_BLACKJACK = "You're in a Blackjack game! Finish that first."


class Gambling(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: GamblingService = bot.gambling

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        original = getattr(error, "original", error)
        if not isinstance(original, EconomyError):
            return
        interaction.extras["error_handled"] = True
        if interaction.response.is_done():
            await interaction.edit_original_response(
                content=None, embed=error_embed(original.message), view=None
            )
        else:
            await interaction.response.send_message(
                embed=error_embed(original.message), ephemeral=True
            )

    def _in_blackjack(self, user_id: int) -> bool:
        return user_id in self.bot.active_blackjack_players

    # ---------------- Roll and slots ----------------

    async def _roll(self, interaction, bet, amount, percent) -> None:
        rnd = await self.service.play_roll(interaction.user.id, bet)
        view = PlayAgainView(
            interaction.user.id, amount, percent, self._roll, self.service, "Roll Again"
        )
        view.message = await interaction.edit_original_response(
            content=None, embed=roll_embed(rnd, interaction.user), view=view
        )

    async def _slots(self, interaction, bet, amount, percent) -> None:
        rnd = await self.service.play_slots(interaction.user.id, bet)
        view = PlayAgainView(
            interaction.user.id,
            amount,
            percent,
            self._slots,
            self.service,
            "Spin Again",
            info=slots_paytable_embed,
        )
        view.message = await interaction.edit_original_response(
            content=None,
            embed=slots_embed(rnd, interaction.user),
            view=view,
        )

    async def _start(self, interaction, amount, action, game: str, play) -> None:
        if self._in_blackjack(interaction.user.id):
            await interaction.response.send_message(
                embed=error_embed(IN_BLACKJACK), ephemeral=True
            )
            return
        await interaction.response.defer()
        percent = action.value if action else None
        bet = await self.service.resolve_bet(interaction.user.id, amount, percent, game)
        await play(interaction, bet, amount, percent)

    @app_commands.command(name="roll", description="Roll a dice against the dealer")
    @app_commands.describe(
        amount="The amount to bet", action="Choose a percentage of your balance"
    )
    @app_commands.choices(action=PERCENT_CHOICES)
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def roll(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[int, 1, None] | None = None,
        action: app_commands.Choice[str] | None = None,
    ):
        await self._start(interaction, amount, action, "roll", self._roll)

    @app_commands.command(name="slots", description="Play a game of slots")
    @app_commands.describe(
        amount="The amount to bet", action="Choose a percentage of your balance"
    )
    @app_commands.choices(action=PERCENT_CHOICES)
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def slots(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[int, 1, None] | None = None,
        action: app_commands.Choice[str] | None = None,
    ):
        await self._start(interaction, amount, action, "slots", self._slots)

    # ---------------- Blackjack ----------------

    @app_commands.command(name="blackjack", description="Play a game of blackjack")
    @app_commands.describe(
        amount="The amount to bet", action="Choose a percentage of your balance"
    )
    @app_commands.choices(action=PERCENT_CHOICES)
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def blackjack(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[int, 1, None] | None = None,
        action: app_commands.Choice[str] | None = None,
    ):
        if self._in_blackjack(interaction.user.id):
            await interaction.response.send_message(
                embed=error_embed("You're already in a Blackjack game!"),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        percent = action.value if action else None
        bet = await self.service.resolve_bet(
            interaction.user.id, amount, percent, "blackjack"
        )
        await self._blackjack(interaction, bet, amount, percent)

    async def _blackjack(self, interaction, bet, amount, percent) -> None:
        user_id = interaction.user.id
        if self._in_blackjack(user_id):  # e.g. Play Again pressed twice
            raise EconomyError("You're already in a Blackjack game!")
        self.bot.active_blackjack_players.add(user_id)
        try:
            table = await self.service.start_blackjack(user_id, bet)
        except BaseException:
            self.bot.active_blackjack_players.discard(user_id)
            raise

        def end() -> None:
            self.bot.active_blackjack_players.discard(user_id)

        def again() -> PlayAgainView:
            return PlayAgainView(
                user_id, amount, percent, self._blackjack, self.service, "Play Again"
            )

        if table.game.done:  # opening blackjack
            try:
                rnd = await self.service.settle_blackjack(table)
            finally:
                end()
            view = again()
            view.message = await interaction.edit_original_response(
                content=None,
                embed=blackjack_result_embed(table, rnd, interaction.user),
                view=view,
            )
            return

        view = BlackjackView(table, self.service, end, again)
        view.message = await interaction.edit_original_response(
            content=None,
            embed=blackjack_progress_embed(table, opening=True, user=interaction.user),
            view=view,
        )


async def setup(bot) -> None:
    await bot.add_cog(Gambling(bot))
