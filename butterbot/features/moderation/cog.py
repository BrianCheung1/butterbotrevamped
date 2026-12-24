"""/mute and /unmute, using Discord timeouts."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.checks import is_owner, is_owner_or_mod_check
from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.features.economy.views import FORM_TIMEOUT
from butterbot.features.moderation import rules

DEFAULT_MINUTES = int(rules.DEFAULT_MUTE.total_seconds() // 60)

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


class MuteForm(discord.ui.Modal):
    """Right-click a member, Apps, Mute: how long and why, then the same mute
    as /mute."""

    def __init__(self, member: discord.Member, on_submit) -> None:
        super().__init__(title=f"Mute {member.display_name}"[:45], timeout=FORM_TIMEOUT)
        self.submit = on_submit
        self.duration = discord.ui.Select(
            options=[
                discord.SelectOption(
                    label=name, value=str(minutes), default=minutes == DEFAULT_MINUTES
                )
                for name, minutes in rules.DURATIONS
            ]
        )
        self.reason = discord.ui.TextInput(
            placeholder="No reason provided",
            required=False,
            max_length=rules.MAX_REASON,
        )
        self.add_item(discord.ui.Label(text="How long", component=self.duration))
        self.add_item(
            discord.ui.Label(
                text="Reason",
                description="Optional; saved with the timeout in the audit log",
                component=self.reason,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        minutes = int(self.duration.values[0]) if self.duration.values else None
        await self.submit(
            interaction, minutes, self.reason.value or "No reason provided"
        )


class Moderation(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        # Right-click a member, Apps, Mute (mods only, like /mute).
        self.mute_menu_item = app_commands.ContextMenu(
            name="Mute",
            callback=self.mute_menu,
            allowed_contexts=app_commands.AppCommandContext(guild=True),
        )
        self.mute_menu_item.default_permissions = discord.Permissions(
            moderate_members=True
        )
        self.mute_menu_item.add_check(is_owner_or_mod_check)

    async def cog_load(self) -> None:
        self.bot.tree.add_command(self.mute_menu_item)

    async def cog_unload(self) -> None:
        self.bot.tree.remove_command(
            self.mute_menu_item.name, type=self.mute_menu_item.type
        )

    async def mute_menu(
        self, interaction: discord.Interaction, member: discord.Member
    ) -> None:
        if await self.refuse(interaction, member, "mute"):
            return

        async def mute(submitted: discord.Interaction, minutes, reason) -> None:
            await self._mute(submitted, member, minutes, reason)

        await interaction.response.send_modal(MuteForm(member, mute))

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
            await refuse(interaction, refused)
        return bool(refused)

    @app_commands.command(name="mute", description="Mute a member for a while.")
    @app_commands.describe(
        member="Who to mute",
        duration="How long; leave empty for 1 hour",
        reason="Why they're muted",
    )
    @app_commands.choices(
        duration=[
            app_commands.Choice(name=name, value=minutes)
            for name, minutes in rules.DURATIONS
        ]
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.check(is_owner_or_mod_check)
    async def mute(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        duration: int | None = None,
        reason: str = "No reason provided",
    ) -> None:
        await self._mute(interaction, member, duration, reason)

    async def _mute(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        duration: int | None,
        reason: str,
    ) -> None:
        if await self.refuse(interaction, member, "mute"):
            return
        reason = rules.clean_reason(reason)
        length = rules.mute_length(duration)
        try:
            await member.timeout(length, reason=reason)
        except discord.Forbidden:
            await refuse(
                interaction,
                "I don't have permission to mute this member. They may have a "
                "higher role than me.",
            )
            return
        logger.info(f"{interaction.user.id} muted {member.id} for {length}")
        until = discord.utils.utcnow() + length
        embed = embeds.make(
            "🔇 Member muted",
            description=f"{member.mention} is muted until {embeds.relative(until)}.",
            color=embeds.Color.WARNING,
            stamped=False,
        )
        embeds.add_lines(
            embed,
            embeds.fact("📝 Reason", reason),
            embeds.fact("👮 By", interaction.user.mention),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="unmute", description="Unmute a member (remove their timeout)."
    )
    @app_commands.describe(member="Who to unmute", reason="Why they're unmuted")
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
        if not member.is_timed_out():
            await refuse(interaction, f"{member.mention} isn't muted.")
            return
        reason = rules.clean_reason(reason)
        try:
            await member.timeout(None, reason=reason)
        except discord.Forbidden:
            await refuse(interaction, "I don't have permission to unmute this member.")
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
