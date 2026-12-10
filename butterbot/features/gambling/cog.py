"""/roll, /slots and /blackjack. Money moves through GamblingService."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.embeds import error_embed
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import refusal_embed
from butterbot.features.gambling.service import GamblingService
from butterbot.features.gambling.views import (
    BlackjackView,
    PlayAgainView,
    blackjack_progress_embed,
    blackjack_result_embed,
    blackjack_rules_embed,
    roll_embed,
    roll_rules_embed,
    slots_embed,
    slots_paytable_embed,
)

AMOUNT_HELP = "How much to bet: 5000, 5k, 50% or all. Leave empty for your last bet"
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
        embed = await refusal_embed(
            self.bot.economy.repo, interaction.user.id, original
        )
        if interaction.response.is_done():
            await interaction.edit_original_response(
                content=None, embed=embed, view=None
            )
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)

    def _in_blackjack(self, user_id: int) -> bool:
        return user_id in self.bot.active_blackjack_players

    # ---------------- The amount box ----------------

    async def _suggest(
        self, interaction: discord.Interaction, current: str, game: str
    ) -> list[app_commands.Choice[str]]:
        options = await self.service.suggestions(interaction.user.id, game, current)
        return [app_commands.Choice(name=n, value=v) for n, v in options]

    async def _bet(self, interaction, amount: str | None, game: str) -> int | None:
        """Check the bet before anything is posted, so a refusal is private.
        None when it was refused (the error is already sent)."""
        if self._in_blackjack(interaction.user.id):
            await interaction.response.send_message(
                embed=error_embed(IN_BLACKJACK), ephemeral=True
            )
            return None
        return await self.service.resolve_bet(interaction.user.id, amount, game)

    # ---------------- Roll and slots ----------------

    async def _roll(self, interaction, bet, amount) -> None:
        rnd = await self.service.play_roll(interaction.user.id, bet)
        view = PlayAgainView(
            interaction.user.id, "roll", amount, self._roll, self.service,
            "Roll Again", info=roll_rules_embed,
        )  # fmt: skip
        view.message = await interaction.edit_original_response(
            content=None, embed=roll_embed(rnd, interaction.user), view=view
        )

    async def _slots(self, interaction, bet, amount) -> None:
        rnd = await self.service.play_slots(interaction.user.id, bet)
        view = PlayAgainView(
            interaction.user.id, "slots", amount, self._slots, self.service,
            "Spin Again", info=slots_paytable_embed, info_label=("Paytable", "📜"),
        )  # fmt: skip
        view.message = await interaction.edit_original_response(
            content=None,
            embed=slots_embed(rnd, interaction.user),
            view=view,
        )

    async def _start(self, interaction, amount, game: str, play) -> None:
        bet = await self._bet(interaction, amount, game)
        if bet is None:
            return
        await interaction.response.defer()
        await play(interaction, bet, amount)

    @app_commands.command(name="roll", description="Roll a dice against the dealer")
    @app_commands.describe(amount=AMOUNT_HELP)
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def roll(self, interaction: discord.Interaction, amount: str | None = None):
        await self._start(interaction, amount, "roll", self._roll)

    @roll.autocomplete("amount")
    async def _roll_amounts(self, interaction: discord.Interaction, current: str):
        return await self._suggest(interaction, current, "roll")

    @app_commands.command(name="slots", description="Play a game of slots")
    @app_commands.describe(amount=AMOUNT_HELP)
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def slots(self, interaction: discord.Interaction, amount: str | None = None):
        await self._start(interaction, amount, "slots", self._slots)

    @slots.autocomplete("amount")
    async def _slots_amounts(self, interaction: discord.Interaction, current: str):
        return await self._suggest(interaction, current, "slots")

    # ---------------- Blackjack ----------------

    @app_commands.command(name="blackjack", description="Play a game of blackjack")
    @app_commands.describe(amount=AMOUNT_HELP)
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def blackjack(
        self, interaction: discord.Interaction, amount: str | None = None
    ):
        await self._start(interaction, amount, "blackjack", self._blackjack)

    @blackjack.autocomplete("amount")
    async def _blackjack_amounts(self, interaction: discord.Interaction, current: str):
        return await self._suggest(interaction, current, "blackjack")

    async def _blackjack(self, interaction, bet, amount) -> None:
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
                user_id, "blackjack", amount, self._blackjack, self.service,
                "Play Again", info=blackjack_rules_embed,
            )  # fmt: skip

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
