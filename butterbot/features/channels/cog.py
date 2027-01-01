"""/settings notifications: choose what the bot posts where (panel in views.py),
and the welcome card a server gets when the bot joins (welcome.py)."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import activity, replies
from butterbot.core.checks import is_owner, is_owner_or_mod_check, owner_command
from butterbot.core.logger import setup_logger
from butterbot.features.channels import rules
from butterbot.features.channels.service import ChannelService
from butterbot.features.channels.views import (
    NotificationsPanel,
    Panel,
    fetch_uncached,
)
from butterbot.features.channels.welcome import (
    WelcomeCard,
    server_note,
    welcome_channel,
)

logger = setup_logger("Channels")


class Channels(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: ChannelService = bot.channels

    async def cog_load(self) -> None:
        # One copy, so old welcome cards' buttons still answer after a restart.
        self.bot.add_view(self._welcome())

    def _welcome(self) -> WelcomeCard:
        return WelcomeCard(self._setup_click, self._help_click)

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        """A new server gets the welcome card, once, and the owner hears."""
        activity.start(activity.Activity("Welcoming a new server", where=guild.name))
        logger.info(f"Joined {guild.name} ({guild.id}), {guild.member_count} members")
        channel = welcome_channel(guild)
        if channel is None:
            logger.info(f"No channel to welcome {guild.id} in")
        else:
            try:
                await channel.send(view=self._welcome())
            except discord.HTTPException as e:
                logger.warning(f"Couldn't welcome {guild.id}: {e}")
        added_by = await self._added_by(guild)
        await self._tell_owner(server_note(
            guild, joined=True, servers=len(self.bot.guilds), added_by=added_by
        ))  # fmt: skip

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        """Kicked, or the server was deleted: the owner hears. The server's
        data stays, in case it adds the bot back."""
        activity.start(activity.Activity("A server removed the bot", where=guild.name))
        logger.info(f"Left {guild.name} ({guild.id})")
        await self._tell_owner(
            server_note(guild, joined=False, servers=len(self.bot.guilds))
        )

    async def _added_by(self, guild: discord.Guild) -> int | None:
        """Who added the bot, from the audit log (None without View Audit Log)."""
        try:
            async for entry in guild.audit_logs(
                limit=5, action=discord.AuditLogAction.bot_add
            ):
                if entry.target and entry.target.id == self.bot.user.id:
                    return entry.user.id if entry.user else None
        except discord.HTTPException:
            pass
        return None

    async def _tell_owner(self, note: discord.Embed) -> None:
        """The owner's Servers channel, or the error log until one is set."""
        channels, _ = await self.service.channels_for(
            self.bot, rules.SERVERS, rules.ERROR_LOG
        )
        for channel in channels:
            try:
                await channel.send(embed=note)
            except discord.HTTPException as e:
                logger.warning(f"Couldn't post a server note: {e}")

    @owner_command
    @app_commands.command(
        name="welcome", description="Post the card a new server gets, here."
    )
    async def welcome(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(view=self._welcome())

    async def _setup_click(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not is_owner_or_mod_check(interaction):
            await replies.refuse(
                interaction,
                "Only mods (members who can time people out) can set up the "
                "bot's channels. Ask one to press this or run "
                "`/settings notifications`.",
            )
            return
        await self._open_panel(interaction)

    async def _help_click(self, interaction: discord.Interaction) -> None:
        info = self.bot.get_cog("Info")  # /help's screen, as the clicker's own
        if info is None:
            await replies.refuse(
                interaction, "Help isn't loaded right now: try `/help`."
            )
            return
        await interaction.response.send_message(
            view=info.help(interaction.user.id), ephemeral=True
        )

    # Hidden from members who can't time people out, matching each command's
    # check. Discord sets who sees a command on the group, never a subcommand;
    # server admins can change it in Server Settings > Integrations.
    group = app_commands.Group(
        name="settings",
        description="The bot's settings for this server (mods)",
        guild_only=True,
        default_permissions=discord.Permissions(moderate_members=True),
    )

    @group.command(
        name="notifications",
        description="Choose what the bot posts in which channel.",
    )
    @app_commands.check(is_owner_or_mod_check)
    async def notifications(self, interaction: discord.Interaction) -> None:
        await self._open_panel(interaction)

    async def _open_panel(self, interaction: discord.Interaction) -> None:
        """The notifications panel, privately (from the command or the welcome
        card's Set up channels)."""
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
        await NotificationsPanel(panel).open(interaction, ephemeral=True)


async def setup(bot) -> None:
    await bot.add_cog(Channels(bot))
