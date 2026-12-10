"""/valorant stats|mmr|leaderboard, the dev remove commands, and the two loops:
the midnight leaderboard post and the 6-hour rank refresh."""

import os
from datetime import UTC
from datetime import time as clock_time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import embeds
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.logger import setup_logger
from butterbot.features.valorant import rules, views
from butterbot.features.valorant.api import (
    ApiUnavailable,
    HenrikClient,
    PlayerNotFound,
    RateLimited,
    ValorantError,
    ValorantNotConfigured,
)
from butterbot.features.valorant.repository import PlayerRepository
from butterbot.features.valorant.service import ValorantService

DEV_GUILD_ID = int(os.getenv("DEV_GUILD_ID"))
LEADERBOARD_CHANNEL = "leaderboard_announcements_channel_id"
REFRESH_PAUSE = 60  # seconds between refresh batches, to leave room for commands

logger = setup_logger("Valorant")


def error_text(error: ValorantError, name: str = "", tag: str = "") -> str:
    who = f"**{name}#{tag}**" if name else "That player"
    if isinstance(error, ValorantNotConfigured):
        return "Valorant isn't set up on this bot yet."
    if isinstance(error, PlayerNotFound):
        return f"{who} wasn't found. Check the name, tag and region."
    if isinstance(error, RateLimited):
        return f"Too many requests. Try again in {error.retry_after:.0f} seconds."
    if isinstance(error, ApiUnavailable):
        return "The Valorant API isn't responding. Try again later."
    return str(error)


class Valorant(commands.Cog):
    group = app_commands.Group(
        name="valorant",
        description="Valorant ranks, stats and the leaderboard",
        allowed_installs=app_commands.AppInstallationType(guild=True, user=True),
        allowed_contexts=app_commands.AppCommandContext(
            guild=True, dm_channel=True, private_channel=True
        ),
    )

    def __init__(self, bot) -> None:
        self.bot = bot
        self.api = HenrikClient()
        self.repo = PlayerRepository(bot.database)
        self.service = ValorantService(self.api, self.repo)

    async def cog_load(self) -> None:
        if not self.api.configured:
            logger.warning("VAL_KEY is not set; Valorant commands will say so.")
            return
        self.daily_leaderboard.start()
        self.refresh_ranks.start()

    async def cog_unload(self) -> None:
        self.daily_leaderboard.cancel()
        self.refresh_ranks.cancel()
        await self.api.close()

    # ---------------- Autocomplete ----------------

    async def name_autocomplete(self, interaction: discord.Interaction, current: str):
        try:
            names = await self.repo.search_names(current)
        except Exception as e:  # autocomplete must never raise
            logger.warning(f"Name autocomplete failed: {e}")
            return []
        return [app_commands.Choice(name=n, value=n) for n in names]

    async def tag_autocomplete(self, interaction: discord.Interaction, current: str):
        name = getattr(interaction.namespace, "name", None)
        if not name:
            return []
        try:
            tags = await self.repo.search_tags(name, current)
        except Exception as e:
            logger.warning(f"Tag autocomplete failed: {e}")
            return []
        return [app_commands.Choice(name=t, value=t) for t in tags]

    async def _fail(self, interaction, text: str) -> None:
        await interaction.followup.send(embed=embeds.error_embed(text), ephemeral=True)

    # ---------------- Commands ----------------

    @group.command(name="stats", description="Show player competitive stats")
    @app_commands.describe(
        name="Player's username",
        tag="Player's tag",
        region="Region (e.g., na, eu)",
        time="Time window in hours",
    )
    @app_commands.autocomplete(name=name_autocomplete, tag=tag_autocomplete)
    async def stats(
        self,
        interaction: discord.Interaction,
        name: str,
        tag: str,
        region: str | None = rules.DEFAULT_REGION,
        time: app_commands.Range[int, 1, 24 * 30] | None = rules.DEFAULT_HOURS,
    ) -> None:
        await interaction.response.defer()
        name, tag = name.strip().lower(), tag.strip().lower()
        region = (region or rules.DEFAULT_REGION).strip().lower()
        hours = time or rules.DEFAULT_HOURS
        try:
            report = await self.service.stats(name, tag, region, hours)
        except ValorantError as e:
            logger.info(f"[VALORANT] {name}#{tag} failed: {type(e).__name__}: {e}")
            await self._fail(interaction, error_text(e, name, tag))
            return
        pages = [views.stats_embed(report)]
        board = views.scoreboard_embed(report.latest_details, report.puuid)
        if board:
            pages.append(board)
        await interaction.followup.send(embeds=pages)

    @group.command(
        name="mmr", description="View a Valorant player's recent MMR history."
    )
    @app_commands.describe(
        name="Player's username",
        tag="Player's tag",
        region="Player's region (e.g., na, eu)",
        time="How far back to look (in hours)",
    )
    @app_commands.autocomplete(name=name_autocomplete, tag=tag_autocomplete)
    async def mmr(
        self,
        interaction: discord.Interaction,
        name: str,
        tag: str,
        time: app_commands.Range[int, 1, 24 * 30] | None = rules.DEFAULT_HOURS,
        region: str | None = rules.DEFAULT_REGION,
    ) -> None:
        await interaction.response.defer()
        name, tag = name.strip().lower(), tag.strip().lower()
        region = (region or rules.DEFAULT_REGION).strip().lower()
        try:
            report = await self.service.mmr(
                name, tag, region, time or rules.DEFAULT_HOURS
            )
        except ValorantError as e:
            logger.info(f"[VALORANT] {name}#{tag} failed: {type(e).__name__}: {e}")
            await self._fail(interaction, error_text(e, name, tag))
            return
        except ValueError as e:  # the API answered without a current rank
            logger.warning(f"Odd MMR data for {name}#{tag}: {e}")
            await self._fail(interaction, f"Couldn't read **{name}#{tag}**'s rank.")
            return
        logger.info(f"[VALORANT] {name}#{tag}: {report.rank.name} {report.rank.rr} RR")
        pages = views.mmr_pages(report)
        if len(pages) == 1:
            await interaction.followup.send(embed=pages[0])
        else:
            await interaction.followup.send(
                embed=pages[0], view=views.Pages(pages, interaction)
            )

    @group.command(name="leaderboard", description="View the Valorant leaderboard.")
    @app_commands.describe(
        name="Player's username to look up their rank", tag="Player's tag"
    )
    @app_commands.autocomplete(name=name_autocomplete, tag=tag_autocomplete)
    async def leaderboard(
        self,
        interaction: discord.Interaction,
        name: str | None = None,
        tag: str | None = None,
    ) -> None:
        await interaction.response.defer()
        board = await self.service.leaderboard()
        if name and tag:
            key = (name.strip().lower(), tag.strip().lower())
            for position, entry in enumerate(board, 1):
                if (entry["name"], entry["tag"]) == key:
                    await interaction.followup.send(
                        embed=views.placement_embed(entry, position, len(board))
                    )
                    return
            await self._fail(
                interaction,
                f"**{key[0]}#{key[1]}** isn't on the leaderboard. "
                "Use `/valorant mmr` to add them.",
            )
            return
        view = views.LeaderboardView(board, interaction)
        await interaction.followup.send(embed=view.generate_embed(), view=view)

    @app_commands.command(
        name="valorant-remove", description="Remove a Valorant player from the database"
    )
    @app_commands.describe(name="Player's username", tag="Player's tag")
    @app_commands.autocomplete(name=name_autocomplete, tag=tag_autocomplete)
    @app_commands.guilds(DEV_GUILD_ID)
    @app_commands.check(is_owner_or_mod_check)
    async def remove(
        self, interaction: discord.Interaction, name: str, tag: str
    ) -> None:
        await self._remove(interaction, [(name.strip().lower(), tag.strip().lower())])

    @app_commands.command(
        name="valorant-bulk-remove",
        description="Remove multiple players from the leaderboard",
    )
    @app_commands.describe(
        players="Comma-separated list of players (format: name#tag,name#tag)"
    )
    @app_commands.guilds(DEV_GUILD_ID)
    @app_commands.check(is_owner_or_mod_check)
    async def bulk_remove(self, interaction: discord.Interaction, players: str) -> None:
        parsed = rules.parse_players(players)
        if not parsed:
            await interaction.response.send_message(
                embed=embeds.error_embed("Use the format `name#tag, name#tag`."),
                ephemeral=True,
            )
            return
        await self._remove(interaction, parsed)

    async def _remove(self, interaction, players: list[tuple[str, str]]) -> None:
        await interaction.response.defer()
        removed = await self.service.remove(players)
        missing = [p for p in players if p not in removed]
        logger.info(f"[VALORANT] {interaction.user.id} removed {removed}")
        await interaction.followup.send(embed=views.removal_embed(removed, missing))

    # ---------------- Loops ----------------

    @tasks.loop(time=clock_time(0, 0, tzinfo=UTC))
    async def daily_leaderboard(self) -> None:
        # Errors are caught so one bad night doesn't stop the loop for good.
        try:
            board = await self.service.leaderboard()
            await self.bot.channels.broadcast(
                self.bot,
                LEADERBOARD_CHANNEL,
                views.LeaderboardView(board).generate_embed(),
                view=lambda: views.LeaderboardView(board, timeout=86400),
            )
        except Exception:
            logger.exception("Daily Valorant leaderboard failed")

    @tasks.loop(hours=6)
    async def refresh_ranks(self) -> None:
        try:
            await self.service.refresh(pause=REFRESH_PAUSE)
        except Exception:
            logger.exception("Valorant rank refresh failed")

    @daily_leaderboard.before_loop
    @refresh_ranks.before_loop
    async def _wait_until_ready(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot) -> None:
    await bot.add_cog(Valorant(bot))
