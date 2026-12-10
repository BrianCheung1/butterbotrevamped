"""/channel set, /channel remove and /channel list."""

import discord
from discord import app_commands
from discord.app_commands import Choice
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.logger import setup_logger
from butterbot.features.channels import rules
from butterbot.features.channels.rules import TYPES
from butterbot.features.channels.service import ChannelService

logger = setup_logger("Channels")
CHOICES = [Choice(name=t.name, value=t.key) for t in TYPES]


def can_post_in(channel) -> bool:
    """Voice/stage channels and archived threads can't take announcements."""
    if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
        return False
    return not (isinstance(channel, discord.Thread) and channel.archived)


class Channels(commands.Cog):
    group = app_commands.Group(
        name="channel",
        description="Choose which channels the bot posts in",
        guild_only=True,
    )

    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: ChannelService = bot.channels

    @group.command(
        name="set",
        description="Set the current channel for a specific purpose (admin only).",
    )
    @app_commands.choices(channel_type=CHOICES)
    @app_commands.check(is_owner_or_mod_check)
    async def set_channel(
        self, interaction: discord.Interaction, channel_type: Choice[str]
    ) -> None:
        kind = rules.channel_type(channel_type.value)
        if not can_post_in(interaction.channel):
            await interaction.response.send_message(
                embed=embeds.error_embed(
                    "Use a text channel. Voice channels and archived threads "
                    "can't be notification channels."
                ),
                ephemeral=True,
            )
            return
        await self.service.repo.set(
            interaction.guild.id, kind.key, interaction.channel.id
        )
        logger.info(
            f"Set {kind.key} to {interaction.channel.id} in {interaction.guild.id}"
        )
        await interaction.response.send_message(
            embed=embeds.success(
                "Channel set",
                description=(
                    f"{kind.emoji} **{kind.name}** will be posted in "
                    f"{interaction.channel.mention}."
                ),
                footer="Use /channel remove to unset it.",
            ),
            ephemeral=True,
        )

    @group.command(
        name="remove",
        description="Unset a specific announcement/feature channel (admin only).",
    )
    @app_commands.choices(channel_type=CHOICES)
    @app_commands.check(is_owner_or_mod_check)
    async def remove_channel(
        self, interaction: discord.Interaction, channel_type: Choice[str]
    ) -> None:
        kind = rules.channel_type(channel_type.value)
        previous = await self.service.repo.get(interaction.guild.id, kind.key)
        if not await self.service.repo.remove(interaction.guild.id, kind.key):
            await interaction.response.send_message(
                embed=embeds.info(
                    "Nothing to remove", description=f"**{kind.name}** wasn't set."
                ),
                ephemeral=True,
            )
            return
        logger.info(f"Removed {kind.key} in {interaction.guild.id}")
        embed = embeds.success(
            "Channel removed",
            description=f"{kind.emoji} **{kind.name}** won't be posted any more.",
        )
        embed.add_field(name="Was", value=f"<#{previous}>")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @group.command(
        name="list",
        description="Show all configured notification channels (admin only).",
    )
    @app_commands.check(is_owner_or_mod_check)
    async def list_channels(self, interaction: discord.Interaction) -> None:
        settings = await self.service.repo.all(interaction.guild.id)
        embed = embeds.info(
            "📋 Notification channels", description=interaction.guild.name
        )
        configured = 0
        for kind in TYPES:
            channel_id = settings[kind.key]
            if channel_id is None:
                status = "⚪ Not set"
            elif interaction.guild.get_channel_or_thread(channel_id) is None:
                status = f"❌ Deleted channel (`{channel_id}`)"
            else:
                status = f"✅ <#{channel_id}>"
                configured += 1
            embed.add_field(
                name=f"{kind.emoji} {kind.name}",
                value=f"{status}\n-# {kind.description}",
                inline=False,
            )
        embed.set_footer(
            text=f"{configured}/{len(TYPES)} set • Change with /channel set"
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot) -> None:
    await bot.add_cog(Channels(bot))
