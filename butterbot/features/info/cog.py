"""/help, /ping and /invite, and the bot's rotating status."""

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import activity, embeds, lasting, layout
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.features.info.help import (
    HELP_KEY,
    OVERVIEW,
    command_groups,
    help_post,
    invite_url,
)
from butterbot.features.info.rules import status_lines

STATUS_EVERY = 3  # minutes each status line shows


class Info(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.turn = 0  # which status line shows next

    async def cog_load(self) -> None:
        lasting.register(self.bot, HELP_KEY, self._help_page)
        start_jobs(self.bot, self.rotate_status)

    def cog_unload(self) -> None:
        lasting.forget(HELP_KEY)
        self.rotate_status.cancel()

    @tasks.loop(minutes=STATUS_EVERY)
    @keep_running
    async def rotate_status(self) -> None:
        """Shows the next status line under the bot's name: /help, servers,
        tonight's jackpot, the version."""
        await self.show_status(self.turn)
        self.turn += 1

    @rotate_status.before_loop
    async def _before_rotate(self) -> None:
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """A reconnect can drop the status: show the line it last showed again."""
        activity.start(activity.Activity("Showing the bot's status after connecting"))
        await self.show_status(max(self.turn - 1, 0))

    async def show_status(self, turn: int) -> None:
        lines = status_lines(
            self.bot.version, len(self.bot.guilds), await self.bot.lottery.jackpot()
        )
        line = lines[turn % len(lines)]
        try:
            await self.bot.change_presence(activity=discord.CustomActivity(name=line))
        except discord.ConnectionClosed:
            pass  # reconnecting: on_ready shows it again once connected

    @app_commands.command(name="help", description="Browse the bot's commands.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def help_command(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(view=self.help(interaction.user.id))

    async def _help_page(self, interaction: discord.Interaction, owner: int, key):
        """A section picked on /help, maybe after a restart."""
        return self.help(owner, key)

    def help(self, owner: int, key: str = OVERVIEW) -> layout.Post:
        """/help's screen, also opened by the welcome card's All commands."""
        return help_post(
            owner,
            command_groups(self.bot.tree),
            self.bot.version,
            key,
            servers=len(self.bot.guilds),
            invite=invite_url(self.bot.application_id)
            if self.bot.application_id
            else None,
        )

    @app_commands.command(name="ping", description="Check the bot's latency.")
    async def ping(self, interaction: discord.Interaction) -> None:
        text = f"Latency: **{self.bot.latency * 1000:.0f} ms**"
        if self.bot.version:
            text += f"\nVersion: **v{self.bot.version}** (`/patchnotes`)"
        await interaction.response.send_message(
            embed=embeds.info("🏓 Pong!", description=text)
        )

    @app_commands.command(name="invite", description="Get the bot's invite link.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def invite(self, interaction: discord.Interaction) -> None:
        app = await self.bot.application_info()
        await interaction.response.send_message(view=invite_card(invite_url(app.id)))


def invite_card(url: str) -> layout.Still:
    """/invite: a link button opens Discord's add-a-bot page (no answer from
    the bot needed, so it never stops working)."""
    return layout.Still(
        layout.card(
            layout.heading("💌 Invite Butterbot"),
            layout.section(
                "Add Butterbot to a server you manage.\n"
                "-# You need **Manage Server** there.",
                layout.button("Add to server", url=url),
            ),
        )
    )


async def setup(bot) -> None:
    await bot.add_cog(Info(bot))
