"""/notifications: choose what the bot posts where (panel in views.py)."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.checks import is_owner, is_owner_or_mod_check
from butterbot.features.channels import rules
from butterbot.features.channels.service import ChannelService
from butterbot.features.channels.views import Overview, Panel, fetch_uncached


class Channels(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: ChannelService = bot.channels

    @app_commands.command(
        name="notifications",
        description="Choose what the bot posts in which channel.",
    )
    @app_commands.guild_only()
    # Hidden from members who can't time people out, matching the check below.
    # Server admins can change who sees it in Server Settings > Integrations.
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.check(is_owner_or_mod_check)
    async def notifications(self, interaction: discord.Interaction) -> None:
        # Looking up uncached channels can take longer than Discord waits.
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        settings, events = await self.service.panel_settings(guild.id)
        panel = Panel(
            self.service,
            guild,
            interaction.channel,
            settings,
            interaction.user.id,
            # The error log is only for the bot owner; mods never see it.
            rules.visible_types(owner=is_owner(interaction.user.id, self.bot)),
            bot=self.bot,
            events=events,
            fetched=await fetch_uncached(guild, settings, self.service.gone),
        )
        overview = Overview(panel, origin=interaction)
        await interaction.followup.send(
            embed=overview.embed(), view=overview, ephemeral=True
        )


async def setup(bot) -> None:
    await bot.add_cog(Channels(bot))
