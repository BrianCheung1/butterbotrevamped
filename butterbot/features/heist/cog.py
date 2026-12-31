"""/heist: a 60-second window to join, then everyone rolls. Bets are escrowed."""

import asyncio
import random
from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import background
from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.rules import IN_BLACKJACK
from butterbot.features.heist import rules
from butterbot.features.heist.service import Heist, HeistService
from butterbot.features.heist.views import HeistView, results_card

logger = setup_logger("Heist")


class HeistCog(commands.Cog, name="Heist"):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: HeistService = bot.heist
        self.tasks: set[asyncio.Task] = set()

    def cog_unload(self) -> None:
        # Each heist's task refunds its bets when cancelled.
        for task in self.tasks:
            task.cancel()

    @app_commands.command(
        name="heist", description="Start or join a heist to rob the bank."
    )
    async def heist(self, interaction: discord.Interaction) -> None:
        if interaction.user.id in self.bot.active_blackjack_players:
            await refuse(interaction, IN_BLACKJACK)
            return
        try:
            heist = self.service.start(interaction.user.id)
        except EconomyError as e:
            await refuse(interaction, e.message)
            return

        starts_at = utcnow() + timedelta(seconds=rules.COUNTDOWN)
        view = HeistView(
            self.service,
            heist,
            starts_at,
            busy=lambda user_id: (
                IN_BLACKJACK if user_id in self.bot.active_blackjack_players else None
            ),
        )
        try:
            await view.open(interaction)
        except Exception:
            await self.service.call_off(heist)
            raise
        task = background.run(self._run(heist, view), "Heist countdown")
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _run(self, heist: Heist, view: HeistView) -> None:
        try:
            await self._countdown()
            try:
                await view.begin()
            except discord.HTTPException as e:
                logger.warning(f"Couldn't update heist message: {e}")
        except asyncio.CancelledError:
            await self.service.call_off(heist)
            raise
        except Exception:
            logger.exception("Heist countdown failed; settling anyway")
        results = await self.service.finish(heist)
        if results:
            try:
                await view.message.reply(view=results_card(results, random.Random()))
            except discord.HTTPException:
                logger.exception("Couldn't post heist results")

    @staticmethod
    async def _countdown() -> None:
        """The time players have to join."""
        await asyncio.sleep(rules.COUNTDOWN)


async def setup(bot) -> None:
    await bot.add_cog(HeistCog(bot))
