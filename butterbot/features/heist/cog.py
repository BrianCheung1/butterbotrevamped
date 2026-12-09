"""/heist: a 60-second window to join, then everyone rolls. Bets are escrowed."""

import asyncio
import random

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.features.economy.errors import EconomyError
from butterbot.features.heist import rules
from butterbot.features.heist.service import Heist, HeistService
from butterbot.features.heist.views import HeistView, result_message
from logger import setup_logger

logger = setup_logger("Heist")
IN_BLACKJACK = "❌ You are in a Blackjack game! Please finish that first."
PLANNING = "💣 A heist is being planned!"


class HeistCog(commands.Cog, name="Heist"):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: HeistService = bot.heist
        self.tasks: set[asyncio.Task] = set()

    def cog_unload(self) -> None:
        # Each heist's task refunds its bets when cancelled.
        for task in self.tasks:
            task.cancel()

    @app_commands.command(name="heist", description="Join a heist to rob the bank!")
    async def heist(self, interaction: discord.Interaction) -> None:
        if interaction.user.id in self.bot.active_blackjack_players:
            await interaction.response.send_message(IN_BLACKJACK, ephemeral=True)
            return
        try:
            heist = self.service.start(interaction.user.id)
        except EconomyError as e:
            await interaction.response.send_message(e.message, ephemeral=True)
            return

        view = HeistView(self.service, heist)
        try:
            await interaction.response.send_message(
                f"{PLANNING} Click below to join...", view=view
            )
            message = await interaction.original_response()
        except Exception:
            await self.service.call_off(heist)
            raise
        task = asyncio.create_task(self._run(heist, view, message))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _run(
        self, heist: Heist, view: HeistView, message: discord.Message
    ) -> None:
        try:
            await self._countdown(view, message)
        except asyncio.CancelledError:
            await self.service.call_off(heist)
            raise
        except Exception:
            logger.exception("Heist countdown failed; settling anyway")
        results = await self.service.finish(heist)
        if results:
            try:
                await message.channel.send(result_message(results, random.Random()))
            except discord.HTTPException:
                logger.exception("Couldn't post heist results")

    async def _countdown(self, view: HeistView, message: discord.Message) -> None:
        for remaining in range(rules.COUNTDOWN, 0, -1):
            if remaining in rules.ANNOUNCE_AT:
                await self._edit(
                    message,
                    content=f"{PLANNING}\n⏳ Starting in **{remaining}** seconds!",
                )
            await asyncio.sleep(1)
        view.close()
        await self._edit(
            message,
            content=(
                f"{PLANNING}\n💥 The heist has started! Time's up, no more joining!"
            ),
            view=view,
        )

    @staticmethod
    async def _edit(message: discord.Message, **kwargs) -> None:
        try:
            await message.edit(**kwargs)
        except discord.HTTPException as e:
            logger.warning(f"Couldn't update heist message: {e}")


async def setup(bot) -> None:
    await bot.add_cog(HeistCog(bot))
