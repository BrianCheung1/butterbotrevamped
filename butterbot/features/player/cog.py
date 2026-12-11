"""/player: the owner's view of one player, and fixes to their account.

Every fix is posted to the error log channel; the Work and Games tabs reuse
the /stats screens.
"""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.checks import owner_command
from butterbot.core.logger import setup_logger
from butterbot.features.player.repository import PlayerRepository
from butterbot.features.player.service import PlayerService
from butterbot.features.player.views import PlayerPanel
from butterbot.features.stats import views as stats_views

logger = setup_logger("Player")


class Player(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service = PlayerService(PlayerRepository(bot.database, bot.economy.repo))

    async def _post_log(self, embed: discord.Embed) -> None:
        logger.info(
            f"[PLAYER_FIX] {embed.title}: "
            + "; ".join(f"{f.name}: {f.value}" for f in embed.fields)
        )
        errorlog = self.bot.get_cog("ErrorLog")
        if errorlog is not None:
            await errorlog.post(embed)

    @owner_command
    @app_commands.command(
        name="player", description="See a player's whole record, and fix it."
    )
    @app_commands.describe(user="The player (a pasted user ID works too)")
    async def player(
        self, interaction: discord.Interaction, user: discord.User
    ) -> None:
        stats = self.bot.stats

        async def work() -> list[discord.Embed]:
            return [
                stats_views.work_stats_embed(
                    user, await stats.work_stats(user.id), await stats.equipped(user.id)
                )
            ]

        async def games() -> list[discord.Embed]:
            return [
                stats_views.game_stats_embed(user, await stats.game_stats(user.id)),
                stats_views.records_embed(
                    user,
                    await stats.records(user.id),
                    await stats.game_stats(user.id),
                    await stats.heist_stats(user.id),
                ),
                stats_views.heist_steal_embed(
                    user,
                    await stats.heist_stats(user.id),
                    await stats.steal_stats(user.id),
                ),
            ]

        panel = PlayerPanel(
            self.service,
            user,
            interaction.user.id,
            {"work": work, "games": games},
            self._post_log,
            interaction,
        )
        await panel.layout()
        await interaction.response.send_message(
            embeds=await panel.embeds(), view=panel, ephemeral=True
        )


async def setup(bot) -> None:
    await bot.add_cog(Player(bot))
