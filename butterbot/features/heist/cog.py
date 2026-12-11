"""/heist: a 60-second window to join, then everyone rolls. Bets are escrowed."""

import asyncio
import random
from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.clock import utcnow
from butterbot.core.embeds import error_embed
from butterbot.core.logger import setup_logger
from butterbot.features.economy.errors import EconomyError
from butterbot.features.heist import rules
from butterbot.features.heist.service import Heist, HeistService
from butterbot.features.heist.views import HeistView, lobby_embed, results_embed

logger = setup_logger("Heist")
IN_BLACKJACK = "You're in a Blackjack game! Finish that first."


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
            await interaction.response.send_message(
                embed=error_embed(IN_BLACKJACK), ephemeral=True
            )
            return
        try:
            heist = self.service.start(interaction.user.id)
        except EconomyError as e:
            await interaction.response.send_message(
                embed=error_embed(e.message), ephemeral=True
            )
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
            await interaction.response.send_message(
                embed=lobby_embed(heist, starts_at), view=view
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
            await asyncio.sleep(rules.COUNTDOWN)
            view.close()
            await self._edit(
                message,
                embed=lobby_embed(heist, view.starts_at, started=True),
                view=view,
            )
        except asyncio.CancelledError:
            await self.service.call_off(heist)
            raise
        except Exception:
            logger.exception("Heist countdown failed; settling anyway")
        results = await self.service.finish(heist)
        if results:
            try:
                await message.reply(embed=results_embed(results, random.Random()))
            except discord.HTTPException:
                logger.exception("Couldn't post heist results")

    @staticmethod
    async def _edit(message: discord.Message, **kwargs) -> None:
        try:
            await message.edit(**kwargs)
        except discord.HTTPException as e:
            logger.warning(f"Couldn't update heist message: {e}")


async def setup(bot) -> None:
    await bot.add_cog(HeistCog(bot))
