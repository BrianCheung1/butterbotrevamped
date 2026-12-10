"""/notifications: one panel to choose what the bot posts where."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.checks import is_owner, is_owner_or_mod_check
from butterbot.core.logger import setup_logger
from butterbot.features.channels import rules
from butterbot.features.channels.examples import example_embeds
from butterbot.features.channels.rules import ChannelType
from butterbot.features.channels.service import ChannelService

logger = setup_logger("Channels")

POSTABLE = [
    discord.ChannelType.text,
    discord.ChannelType.news,
    discord.ChannelType.public_thread,
    discord.ChannelType.private_thread,
    discord.ChannelType.news_thread,
]


def can_post_in(channel) -> bool:
    """Voice/stage channels and archived threads can't take announcements."""
    if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
        return False
    return not (isinstance(channel, discord.Thread) and channel.archived)


def problem_with(channel, me: discord.Member) -> str | None:
    """Why the bot can't post in `channel`, or None if it can."""
    if not can_post_in(channel):
        return (
            f"{channel.mention} can't take notifications: use a text channel "
            "or an open thread."
        )
    missing = rules.missing_permissions(
        channel.permissions_for(me), in_thread=isinstance(channel, discord.Thread)
    )
    if missing:
        return (
            f"I can't post in {channel.mention}: I need **{', '.join(missing)}** there."
        )
    return None


def is_public(channel) -> bool:
    """True if @everyone can see the channel."""
    return channel.permissions_for(channel.guild.default_role).view_channel


def status(kind: ChannelType, channel_id: int | None, here_id: int, guild) -> str:
    if channel_id is None:
        return "⚪ Not connected"
    if channel_id == here_id:
        return "🟢 Connected here"
    if guild.get_channel_or_thread(channel_id) is None:
        return "❌ Its channel was deleted"
    return f"🟢 Connected in <#{channel_id}>"


def panel_embed(
    guild,
    here,
    settings: dict[str, int | None],
    notice: str | None = None,
    kinds: tuple[ChannelType, ...] = rules.visible_types(owner=False),
) -> discord.Embed:
    lines = [notice, ""] if notice else []
    lines.append(f"Choose what the bot posts in {here.mention}.")
    embed = embeds.info(
        "📋 Notifications",
        description="\n".join(lines),
        footer="Buttons: connect here or disconnect • Menus: any other channel",
    )
    for kind in kinds:
        channel_id = settings[kind.key]
        value = f"{status(kind, channel_id, here.id, guild)}\n-# {kind.description}"
        channel = guild.get_channel_or_thread(channel_id) if channel_id else None
        if kind.private and channel is not None and is_public(channel):
            value += "\n⚠️ Everyone can see this channel: keep it to mods."
        embed.add_field(name=f"{kind.emoji} {kind.name}", value=value, inline=False)
    return embed


class ChannelsPanel(discord.ui.View):
    """Toggle buttons for the channel the panel was opened in, plus a type
    menu and a channel picker for any other channel."""

    def __init__(
        self,
        service: ChannelService,
        guild: discord.Guild,
        here,
        settings: dict[str, int | None],
        owner_id: int,
        kinds: tuple[ChannelType, ...] = rules.visible_types(owner=False),
        bot=None,  # for examples that read live data (the leaderboards)
    ) -> None:
        super().__init__(timeout=600)
        self.bot = bot
        self.service, self.guild, self.here = service, guild, here
        self.settings, self.owner_id, self.kinds = settings, owner_id, kinds
        self.picking: ChannelType | None = None
        self.card: discord.Embed | None = None  # a private "connected" note to send
        self.toggles: dict[str, discord.ui.Button] = {}
        menu_row = -(-len(kinds) // rules.BUTTONS_PER_ROW)  # rows the toggles use
        # One toggle per type, five to a row, then the two menus below them.
        for i, kind in enumerate(kinds):
            button = discord.ui.Button(
                emoji=kind.emoji, label=kind.name, row=i // rules.BUTTONS_PER_ROW
            )
            button.callback = self._toggler(kind)
            self.toggles[kind.key] = button
            self.add_item(button)
        self.kind_menu = discord.ui.Select(
            placeholder="Post somewhere else: choose a notification…",
            options=[
                discord.SelectOption(label=k.name, value=k.key, emoji=k.emoji)
                for k in kinds
            ],
            row=menu_row,
        )
        self.kind_menu.callback = self._choose_kind
        self.add_item(self.kind_menu)
        self.channel_menu = discord.ui.ChannelSelect(
            placeholder="…then choose its channel",
            channel_types=POSTABLE,
            row=menu_row + 1,
        )
        self.channel_menu.callback = self._choose_channel
        self.add_item(self.channel_menu)
        self.example_menu = discord.ui.Select(
            placeholder="👀 See an example of…",
            options=[
                discord.SelectOption(label=k.name, value=k.key, emoji=k.emoji)
                for k in kinds
            ],
            row=menu_row + 2,
        )
        self.example_menu.callback = self._show_example
        self.add_item(self.example_menu)
        self._sync()

    def _sync(self) -> None:
        for key, button in self.toggles.items():
            here = self.settings[key] == self.here.id
            button.style = (
                discord.ButtonStyle.success if here else discord.ButtonStyle.secondary
            )
        for option in self.kind_menu.options:
            option.default = (
                self.picking is not None and option.value == self.picking.key
            )

    def embed(self, notice: str | None = None) -> discord.Embed:
        return panel_embed(self.guild, self.here, self.settings, notice, self.kinds)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            embed=embeds.error_embed("Run `/notifications` to open your own panel."),
            ephemeral=True,
        )
        return False

    async def _show(self, interaction: discord.Interaction, notice: str | None):
        self._sync()
        await interaction.response.edit_message(embed=self.embed(notice), view=self)
        card, self.card = self.card, None
        if card is not None:  # only the person using the panel sees it
            await interaction.followup.send(embed=card, ephemeral=True)

    def _where(self, channel) -> str:
        return "here" if channel.id == self.here.id else f"in {channel.mention}"

    @staticmethod
    def _about(kind: ChannelType) -> str:
        """What it posts, without the notes about setting it up."""
        return kind.description.split(" Until")[0].split(" Only you")[0]

    async def _move(self, kind: ChannelType, channel) -> str:
        """Post `kind` in `channel`, or say why not. Returns the notice to show."""
        problem = problem_with(channel, self.guild.me)
        if problem:
            return f"❌ {problem}"
        before = self.settings[kind.key]
        await self.service.repo.set(self.guild.id, kind.key, channel.id)
        self.settings[kind.key] = channel.id
        logger.info(f"Set {kind.key} to {channel.id} in {self.guild.id}")
        moved = f" (moved from <#{before}>)" if before and before != channel.id else ""
        # Private: nothing is posted in the channel itself.
        self.card = embeds.success(
            f"{kind.emoji} {kind.name} connected {self._where(channel)}",
            description=f"{self._about(kind)}\n-# Moved from <#{before}>."
            if moved
            else self._about(kind),
        )
        return f"🟢 {kind.emoji} **{kind.name}** connected in {channel.mention}{moved}."

    async def _examples(self, kind: ChannelType) -> list[discord.Embed]:
        try:
            return await example_embeds(kind.key, self.bot, self.guild)
        except Exception:  # an example is never worth failing the panel over
            logger.exception(f"Couldn't build the {kind.key} examples")
            return []

    async def _show_example(self, interaction: discord.Interaction) -> None:
        """The chosen notification, as an example, only for you."""
        kind = rules.channel_type(self.example_menu.values[0])
        await interaction.response.defer(ephemeral=True, thinking=True)
        found = await self._examples(kind)
        if not found:
            found = [embeds.error_embed(f"There's no example of {kind.name} yet.")]
        await interaction.followup.send(embeds=found[:10], ephemeral=True)

    def _toggler(self, kind: ChannelType):
        async def toggle(interaction: discord.Interaction) -> None:
            if self.settings[kind.key] == self.here.id:
                await self.service.repo.remove(self.guild.id, kind.key)
                self.settings[kind.key] = None
                logger.info(f"Removed {kind.key} in {self.guild.id}")
                notice = f"⚪ {kind.emoji} **{kind.name}** disconnected."
                self.card = embeds.make(
                    f"⚪ {kind.name} disconnected here",
                    description=f"Nothing more from {kind.name} will be posted in "
                    f"{self.here.mention}.",
                    color=embeds.Color.NEUTRAL,
                )
            else:
                notice = await self._move(kind, self.here)
            await self._show(interaction, notice)

        return toggle

    async def _choose_kind(self, interaction: discord.Interaction) -> None:
        self.picking = rules.channel_type(self.kind_menu.values[0])
        await self._show(
            interaction, f"Now choose a channel for **{self.picking.name}**."
        )

    async def _choose_channel(self, interaction: discord.Interaction) -> None:
        picked = self.channel_menu.values[0]
        channel = self.guild.get_channel_or_thread(picked.id)
        if self.picking is None:
            notice = "Choose a notification in the menu above first."
        elif channel is None:
            notice = f"❌ I can't see {picked.mention}."
        else:
            notice = await self._move(self.picking, channel)
            self.picking = None
        await self._show(interaction, notice)

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True


class Channels(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: ChannelService = bot.channels

    @app_commands.command(
        name="notifications",
        description="Choose what the bot posts in which channel (mods only).",
    )
    @app_commands.guild_only()
    # Hidden from members who can't time people out, matching the check below.
    # Server admins can change who sees it in Server Settings > Integrations.
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.check(is_owner_or_mod_check)
    async def notifications(self, interaction: discord.Interaction) -> None:
        settings = await self.service.repo.all(interaction.guild.id)
        panel = ChannelsPanel(
            self.service,
            interaction.guild,
            interaction.channel,
            settings,
            interaction.user.id,
            # The error log is only for the bot owner; mods never see it.
            rules.visible_types(owner=is_owner(interaction.user.id, self.bot)),
            bot=self.bot,
        )
        await interaction.response.send_message(
            embed=panel.embed(), view=panel, ephemeral=True
        )


async def setup(bot) -> None:
    await bot.add_cog(Channels(bot))
