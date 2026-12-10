"""Owner and moderator tools, registered only in the development server:
/load, /unload, /reload, /reload-dev, /sync, /unsync, /error-test and
/shutdown."""

import os

import discord
from discord import app_commands
from discord.ext import commands
from discord.ext.commands.errors import ExtensionNotLoaded

from butterbot.core import embeds
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.extensions import discover, features, module_name
from butterbot.core.logger import setup_logger
from butterbot.features.admin.events import CommandEvents

DEV_GUILD_ID = int(os.getenv("DEV_GUILD_ID"))
DEV_GUILD = discord.Object(DEV_GUILD_ID)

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


def dev_only(func):
    """Owner or moderator only, registered only in the development server."""
    return app_commands.guilds(DEV_GUILD)(
        app_commands.check(is_owner_or_mod_check)(func)
    )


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

    async def _extension(self, interaction, cog: str, action, verb: str) -> None:
        try:
            await action(module_name(cog))
        except Exception as e:
            logger.error(f"Could not {verb} {cog}: {e}")
            embed = embeds.error_embed(f"Could not {verb} `{cog}`.")
        else:
            embed = embeds.success(f"{verb.capitalize()}ed `{cog}`")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @dev_only
    @app_commands.command(name="load", description="Load a cog")
    @app_commands.describe(cog="The feature or cog to load")
    @app_commands.autocomplete(cog=cog_autocomplete)
    async def load(self, interaction: discord.Interaction, cog: str) -> None:
        await self._extension(interaction, cog, self.bot.load_extension, "load")

    @dev_only
    @app_commands.command(name="unload", description="Unloads a cog.")
    @app_commands.describe(cog="The feature or cog to unload")
    @app_commands.autocomplete(cog=cog_autocomplete)
    async def unload(self, interaction: discord.Interaction, cog: str) -> None:
        await self._extension(interaction, cog, self.bot.unload_extension, "unload")

    async def _reload(self, interaction: discord.Interaction, cog: str | None) -> None:
        await interaction.response.defer(ephemeral=True)
        if cog:
            try:
                fresh = await reload_one(self.bot, module_name(cog))
            except Exception as e:
                logger.error(f"Could not reload {cog}: {e}")
                embed = embeds.error_embed(f"Could not reload `{cog}`.")
            else:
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

    @dev_only
    @app_commands.command(name="reload", description="Reloads a cog or all cogs.")
    @app_commands.describe(cog="The feature or cog to reload (empty for all)")
    @app_commands.autocomplete(cog=cog_autocomplete)
    async def reload(
        self, interaction: discord.Interaction, cog: str | None = None
    ) -> None:
        await self._reload(interaction, cog)

    @dev_only
    @app_commands.command(name="reload-dev", description="Reloads a cog or all cogs.")
    @app_commands.describe(cog="The feature or cog to reload (empty for all)")
    @app_commands.autocomplete(cog=cog_autocomplete)
    async def reload_dev(
        self, interaction: discord.Interaction, cog: str | None = None
    ) -> None:
        await self._reload(interaction, cog)

    @dev_only
    @app_commands.command(
        name="sync",
        description="Synchronizes the slash commands globally or in this guild.",
    )
    @app_commands.describe(scope="Where to sync the commands: `global` or `guild`")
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

    @dev_only
    @app_commands.command(
        name="unsync", description="Unsynchronizes the slash commands."
    )
    @app_commands.describe(scope="Where to remove the commands: `global` or `guild`")
    @app_commands.choices(scope=SCOPES)
    async def unsync(
        self, interaction: discord.Interaction, scope: app_commands.Choice[str]
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild if scope.value == "guild" else None
        self.bot.tree.clear_commands(guild=guild)
        await self.bot.tree.sync(guild=guild)
        where = "in this server" if guild else "globally"
        await interaction.followup.send(
            embed=embeds.warning(
                f"Slash commands removed {where}",
                description="Restart the bot and run /sync to bring them back.",
            ),
            ephemeral=True,
        )

    @dev_only
    @app_commands.command(
        name="error-test",
        description="Fail on purpose, to check the error log channel.",
    )
    async def error_test(self, interaction: discord.Interaction) -> None:
        raise RuntimeError("This is a test error from /error-test.")

    @dev_only
    @app_commands.command(name="shutdown", description="Make the bot shutdown.")
    async def shutdown(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=embeds.info("Shutting down", description="Bye! 👋")
        )
        await self.bot.close()


async def setup(bot) -> None:
    await bot.add_cog(CommandEvents(bot))
    await bot.add_cog(Admin(bot))


async def teardown(bot) -> None:
    # CommandEvents lives in events.py, so unloading this module doesn't remove it.
    await bot.remove_cog("CommandEvents")
