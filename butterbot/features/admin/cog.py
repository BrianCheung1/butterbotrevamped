"""Owner tools, registered only in the development server and hidden there
from non-administrators: /reload, /sync, /error-test, /restart and /bot-stats."""

import asyncio

import discord
from discord import app_commands
from discord.ext import commands
from discord.ext.commands.errors import ExtensionNotLoaded

from butterbot.core import embeds
from butterbot.core.checks import owner_command
from butterbot.core.extensions import discover, features, module_name
from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.features.admin import botstats, repository
from butterbot.features.admin.events import CommandEvents
from butterbot.features.info.help import command_groups

logger = setup_logger("Admin")

SCOPES = [
    app_commands.Choice(name="Global", value="global"),
    app_commands.Choice(name="Guild", value="guild"),
]


async def reload_one(bot, name: str) -> bool:
    """Reload a module, or load it if it wasn't loaded. True if it was loaded fresh."""
    try:
        await bot.reload_extension(name)
        return False
    except ExtensionNotLoaded:
        await bot.load_extension(name)
        return True


async def reload_all(bot) -> list[str]:
    """Reload every cog module. Returns a line per module that failed."""
    failed = []
    for name in discover():
        try:
            await reload_one(bot, name)
            logger.info(f"Reloaded {name}")
        except Exception as e:
            logger.error(f"Failed to reload {name}: {e}")
            failed.append(f"`{name}`: {e}")
    return failed


class Admin(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    async def cog_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        return [
            app_commands.Choice(name=name, value=name)
            for name in features()
            if current.lower() in name.lower()
        ][:25]

    async def _reload(self, interaction: discord.Interaction, cog: str | None) -> None:
        await interaction.response.defer(ephemeral=True)
        if cog:
            try:
                fresh = await reload_one(self.bot, module_name(cog))
            except Exception as e:
                logger.error(f"Could not reload {cog}: {e}")
                await refuse(interaction, f"Could not reload `{cog}`.")
                return
            done = "Loaded" if fresh else "Reloaded"
            embed = embeds.success(f"{done} `{cog}`")
        else:
            failed = await reload_all(self.bot)
            if failed:
                embed = embeds.warning(
                    "Some cogs failed to reload", description="\n".join(failed)
                )
            else:
                embed = embeds.success(
                    "Reloaded everything", description=f"{len(discover())} modules."
                )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @owner_command
    @app_commands.command(
        name="reload", description="Reload one feature, or all of them."
    )
    @app_commands.describe(cog="The feature to reload; leave empty for all")
    @app_commands.autocomplete(cog=cog_autocomplete)
    async def reload(
        self, interaction: discord.Interaction, cog: str | None = None
    ) -> None:
        await self._reload(interaction, cog)

    @owner_command
    @app_commands.command(
        name="sync",
        description="Send the slash commands to Discord, everywhere or to this server.",
    )
    @app_commands.describe(
        scope="Where to send them: `global` or `guild` (this server)"
    )
    @app_commands.choices(scope=SCOPES)
    async def sync(
        self, interaction: discord.Interaction, scope: app_commands.Choice[str]
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild if scope.value == "guild" else None
        synced = await self.bot.tree.sync(guild=guild)
        where = "in this server" if guild else "globally"
        await interaction.followup.send(
            embed=embeds.success(f"Synced {len(synced)} commands {where}"),
            ephemeral=True,
        )

    @owner_command
    @app_commands.command(
        name="error-test",
        description="Fail on purpose, to check the error log channel.",
    )
    async def error_test(self, interaction: discord.Interaction) -> None:
        raise RuntimeError("This is a test error from /error-test.")

    @owner_command
    @app_commands.command(
        name="restart", description="Restart the bot (back in about 10 seconds)."
    )
    async def restart(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=embeds.info(
                "Restarting",
                description="Back in about 10 seconds. (Run locally, it just stops.)",
            ),
            ephemeral=True,
        )
        logger.info(f"Restart requested by {interaction.user.id}")
        await self.bot.close()  # the server's service starts it again

    @owner_command
    @app_commands.command(name="bot-stats", description="Show the bot's stats.")
    async def stats(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        pages = await self._bot_stats_pages()
        await botstats.BotStatsView(
            interaction.user.id, pages, self._bot_stats_pages
        ).open(interaction)

    async def _bot_stats_pages(self) -> dict[str, discord.Embed]:
        """Every /bot-stats tab, as things are now."""
        bot = self.bot
        version = await asyncio.to_thread(botstats.version)
        data = await repository.collect_data(
            bot.database.connection, getattr(bot, "db_path", None)
        )
        usage = getattr(bot, "command_usage", None)
        all_time = await usage.totals() if usage else None
        return {
            "overview": botstats.overview_embed(bot),
            "system": botstats.system_embed(bot, version),
            "data": botstats.data_embed(bot, data),
            "commands": botstats.commands_embed(
                bot, command_groups(bot.tree), all_time
            ),
            "jobs": botstats.jobs_embed(bot),
        }


async def setup(bot) -> None:
    await bot.add_cog(CommandEvents(bot))
    await bot.add_cog(Admin(bot))


async def teardown(bot) -> None:
    # CommandEvents lives in events.py, so unloading this module doesn't remove it.
    await bot.remove_cog("CommandEvents")
