"""/mute and /unmute, using Discord timeouts."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.checks import is_owner, is_owner_or_mod_check
from butterbot.core.logger import setup_logger
from butterbot.features.moderation import rules

logger = setup_logger("Moderation")


def outranks(target: discord.Member, interaction: discord.Interaction) -> bool:
    """True when the target's top role is at or above the moderator's. The
    server owner and the bot owner can act on anyone below the bot."""
    guild = interaction.guild
    if interaction.user.id == guild.owner_id or is_owner(
        interaction.user.id, interaction.client
    ):
        return False
    moderator = guild.get_member(interaction.user.id) or interaction.user
    return target.top_role >= moderator.top_role


class Moderation(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    async def refuse(
        self, interaction: discord.Interaction, member: discord.Member, action: str
    ) -> bool:
        """Send the reason this member can't be (un)muted. True if refused."""
        refused = rules.refusal(
            member.id,
            interaction.user.id,
            self.bot.user.id,
            interaction.guild.owner_id,
            action=action,
            outranked=outranks(member, interaction),
        )
        if refused:
            await interaction.response.send_message(
                embed=embeds.error_embed(refused), ephemeral=True
            )
        return bool(refused)

    @app_commands.command(
        name="mute", description="Mute a member for a certain duration."
    )
    @app_commands.describe(
        member="The member to mute",
        duration="Mute duration in minutes (leave empty for the maximum, 28 days)",
        reason="Reason for the mute",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.check(is_owner_or_mod_check)
    async def mute(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        duration: app_commands.Range[int, 1, rules.MAX_MINUTES] | None = None,
        reason: str = "No reason provided",
    ) -> None:
        if await self.refuse(interaction, member, "mute"):
            return
        reason = rules.clean_reason(reason)
        length = rules.mute_length(duration)
        try:
            await member.timeout(length, reason=reason)
        except discord.Forbidden:
            await interaction.response.send_message(
                embed=embeds.error_embed(
                    "I don't have permission to mute this member. They may have a "
                    "higher role than me."
                ),
                ephemeral=True,
            )
            return
        logger.info(f"{interaction.user.id} muted {member.id} for {length}")
        until = discord.utils.utcnow() + length
        embed = embeds.make(
            "🔇 Member muted",
            description=f"{member.mention} is muted until {embeds.relative(until)}.",
            color=embeds.Color.WARNING,
            user=member,
        )
        embed.add_field(name="Reason", value=reason, inline=False)
        embed.add_field(name="By", value=interaction.user.mention)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="unmute", description="Unmute a member (remove their timeout)."
    )
    @app_commands.describe(member="The member to unmute", reason="Reason for unmuting")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.check(is_owner_or_mod_check)
    async def unmute(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "No reason provided",
    ) -> None:
        if await self.refuse(interaction, member, "unmute"):
            return
        reason = rules.clean_reason(reason)
        try:
            await member.timeout(None, reason=reason)
        except discord.Forbidden:
            await interaction.response.send_message(
                embed=embeds.error_embed(
                    "I don't have permission to unmute this member."
                ),
                ephemeral=True,
            )
            return
        logger.info(f"{interaction.user.id} unmuted {member.id}")
        embed = embeds.success(
            "Member unmuted",
            description=f"{member.mention} can talk again.",
            user=member,
        )
        embed.add_field(name="Reason", value=reason, inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot) -> None:
    await bot.add_cog(Moderation(bot))
