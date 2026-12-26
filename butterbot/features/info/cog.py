"""/help, /ping and /invite."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds, layout
from butterbot.features.info.help import (
    HelpLayout,
    command_groups,
)


class Info(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    @app_commands.command(name="help", description="Browse the bot's commands.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def help_command(self, interaction: discord.Interaction) -> None:
        groups = command_groups(self.bot.tree)
        await HelpLayout(interaction.user.id, groups, self.bot.version).open(
            interaction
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
        url = discord.utils.oauth_url(
            client_id=app.id,
            permissions=discord.Permissions(administrator=True),
            scopes=("bot", "applications.commands"),
        )
        await interaction.response.send_message(view=invite_card(url))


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
