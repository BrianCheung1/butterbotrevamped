"""/patchnotes, and announcing each new release when the bot starts on main.

The releases come from CHANGELOG.md: each player-facing PR adds its version
there, and the first start on main after the merge posts it to every
server's patch notes channel.
"""

import asyncio

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.features.patchnotes.service import PatchNoteService
from butterbot.features.patchnotes.views import HistoryView, release_embed

logger = setup_logger("PatchNotes")
KEY = "patchnotes_channel_id"


class PatchNotes(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: PatchNoteService = bot.patchnotes
        self.started = False
        self._tasks: set[asyncio.Task] = set()

    async def cog_unload(self) -> None:
        for task in self._tasks:
            task.cancel()

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if self.started:
            return  # on_ready fires again on reconnects
        self.started = True
        task = asyncio.create_task(self.announce())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def announce(self) -> None:
        """Post each new release, recording it once posted. One that fails is
        tried again at the next start; the ones after it wait, so versions
        are always announced in order."""
        try:
            for release in await self.service.to_announce():
                stats = await self.bot.channels.broadcast(
                    self.bot, KEY, release_embed(release)
                )
                await self.service.announced(release)
                logger.info(f"Announced v{release.version} in {stats.sent} server(s)")
        except Exception:
            logger.exception("Announcing a new release failed; trying at next start")

    @app_commands.command(
        name="patchnotes", description="Read what changed in each version."
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(version="Which version to read; leave empty for the latest")
    async def patchnotes(
        self, interaction: discord.Interaction, version: str | None = None
    ) -> None:
        releases = await self.service.releases()
        if not releases:
            await interaction.response.send_message(
                embed=embeds.info(
                    "No patch notes yet",
                    description="Nothing has been released so far.",
                ),
                ephemeral=True,
            )
            return
        versions = [r.version for r in releases]
        wanted = (version or "").strip().lower().removeprefix("v")
        if wanted and wanted not in versions:
            await refuse(
                interaction,
                f"There's no version {version}. Pick one from the list, "
                f"e.g. {versions[0]}.",
            )
            return
        start = versions.index(wanted) if wanted else 0
        view = HistoryView(releases, interaction, start)
        await interaction.response.send_message(embed=view.generate_embed(), view=view)

    @patchnotes.autocomplete("version")
    async def version_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        choices = []
        for release in await self.service.releases():
            first = next(iter(release.changes.values()))[0]  # never empty
            label = f"v{release.version} ({release.released}) {first}"
            if current.lower().removeprefix("v") in label.lower():
                choices.append(
                    app_commands.Choice(name=label[:100], value=release.version)
                )
        return choices[:25]


async def setup(bot) -> None:
    await bot.add_cog(PatchNotes(bot))
