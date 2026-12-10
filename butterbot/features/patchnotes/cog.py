"""/patchnote view, /patchnote-check, and the startup check that drafts new notes."""

import asyncio
import os

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.checks import OWNER_ID, is_owner_check
from butterbot.core.logger import setup_logger
from butterbot.features.patchnotes.github import GitHubUnavailable
from butterbot.features.patchnotes.service import PatchNoteService
from butterbot.features.patchnotes.views import (
    EditDraft,
    HistoryView,
    PostDraft,
    SkipDraft,
    draft_embed,
    draft_view,
    note_embed,
)

logger = setup_logger("PatchNotes")
RECHECK_AFTER = 600  # seconds before a second startup check when GitHub is down
DEV_GUILD_ID = int(os.getenv("DEV_GUILD_ID"))
DRAFT_BUTTONS = (PostDraft, EditDraft, SkipDraft)


class PatchNotes(commands.Cog):
    group = app_commands.Group(
        name="patchnote",
        description="What changed in each update",
        allowed_installs=app_commands.AppInstallationType(guild=True, user=True),
        allowed_contexts=app_commands.AppCommandContext(
            guild=True, dm_channel=True, private_channel=True
        ),
    )

    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: PatchNoteService = bot.patchnotes
        self._tasks: set[asyncio.Task] = set()

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(*DRAFT_BUTTONS)

    async def cog_unload(self) -> None:
        self.bot.remove_dynamic_items(*DRAFT_BUTTONS)
        for task in self._tasks:
            task.cancel()

    async def run_check(self) -> str:
        """Look for new merged PRs and DM the owner a draft. Returns a summary."""
        result = await self.service.check()
        if result.draft is None:
            return result.message
        owner = self.bot.get_user(OWNER_ID) or await self.bot.fetch_user(OWNER_ID)
        await owner.send(
            embed=draft_embed(result.draft),
            view=draft_view(result.draft.id),
        )
        return f"{result.message} Sent the draft to your DMs."

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        # on_ready fires again on reconnects; check once per start.
        if getattr(self.bot, "_patchnotes_checked", False):
            return
        self.bot._patchnotes_checked = True
        task = asyncio.create_task(self._startup_check())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _startup_check(self) -> None:
        """The check after a start. If GitHub is down, one line in the log and
        one more try later, instead of a traceback."""
        for attempt in range(2):
            try:
                logger.info(f"Patch notes check: {await self.run_check()}")
                return
            except GitHubUnavailable as e:
                if attempt == 0:
                    logger.warning(
                        f"Patch notes check: {e} Trying again in "
                        f"{RECHECK_AFTER // 60} minutes."
                    )
                    await asyncio.sleep(RECHECK_AFTER)
                else:
                    logger.warning(f"Patch notes check skipped: {e}")
            except Exception:
                logger.exception("Patch notes check failed")
                return

    @app_commands.command(
        name="patchnote-check",
        description="Look for newly merged PRs and DM a patch notes draft",
    )
    @app_commands.check(is_owner_check)
    @app_commands.guilds(DEV_GUILD_ID)
    async def patchnote_check(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            embed = embeds.info("Patch notes check", description=await self.run_check())
        except GitHubUnavailable as e:
            embed = embeds.failure(
                "Patch notes check failed", description=f"{e} Try again later."
            )
        except Exception as e:
            logger.exception("Patch notes check failed")
            embed = embeds.failure("Patch notes check failed", description=str(e))
        await interaction.followup.send(embed=embed, ephemeral=True)

    @group.command(name="view", description="View saved patch notes")
    @app_commands.describe(
        patch_number="(Optional) Patch number to view (1 is the oldest)"
    )
    async def patchnote_view(
        self, interaction: discord.Interaction, patch_number: int | None = None
    ) -> None:
        notes = await self.service.repo.notes()
        if not notes:
            await interaction.response.send_message(
                embed=embeds.info(
                    "No patch notes yet", description="Nothing has been posted so far."
                ),
                ephemeral=True,
            )
            return
        if patch_number is not None:
            if not 1 <= patch_number <= len(notes):
                await interaction.response.send_message(
                    embed=embeds.error_embed(
                        f"There's no patch note #{patch_number}. "
                        f"Pick 1 to {len(notes)}."
                    ),
                    ephemeral=True,
                )
                return
            await interaction.response.send_message(
                embed=note_embed(notes[patch_number - 1])
            )
            return
        view = HistoryView(notes, interaction.user)
        await interaction.response.send_message(embed=view.embed(), view=view)
        view.message = await interaction.original_response()

    @patchnote_view.autocomplete("patch_number")
    async def patch_number_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[int]]:
        choices = []
        for note in reversed(await self.service.repo.notes()):
            snippet = note.changes[:50].strip().replace("\n", " ")
            label = f"Patch #{note.number} - {snippet}"
            if current.lower() in label.lower():
                choices.append(app_commands.Choice(name=label[:100], value=note.number))
        return choices[:25]


async def setup(bot) -> None:
    await bot.add_cog(PatchNotes(bot))
