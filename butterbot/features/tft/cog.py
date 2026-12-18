"""/tft stats and /tft leaderboard, and three jobs: unit, item and trait names
from Community Dragon, the 6-hour rank refresh and the midnight leaderboard post."""

from datetime import UTC
from datetime import time as clock_time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core.layout import begin_refresh
from butterbot.core.logger import setup_logger
from butterbot.core.pagination import forget, lasting, lasting_list
from butterbot.core.replies import refuse
from butterbot.core.scheduling import is_live, keep_running, note, start_jobs
from butterbot.features.channels import rules as channel_rules
from butterbot.features.tft import rules, views
from butterbot.features.tft.api import (
    DEFAULT_REGION,
    REGIONS,
    ApiUnavailable,
    PlayerNotFound,
    RateLimited,
    RiotClient,
    TftError,
    TftNotConfigured,
)
from butterbot.features.tft.repository import TftRepository
from butterbot.features.tft.service import NoGames, TftService

logger = setup_logger("Tft")

NAMES_AT = clock_time(10, 0, tzinfo=UTC)  # a quiet hour for the daily name refresh
BOARD_AT = clock_time(0, 0, tzinfo=UTC)  # with the other nightly leaderboards


def error_text(error: TftError, name: str, tag: str) -> str:
    if isinstance(error, TftNotConfigured):
        return "TFT isn't set up on this bot yet. Ask the bot owner to add a Riot key."
    if isinstance(error, PlayerNotFound):
        return f"**{name}#{tag}** wasn't found. Check the name, tag and region."
    if isinstance(error, RateLimited):
        return f"Too many requests. Try again in {error.retry_after:.0f} seconds."
    if isinstance(error, ApiUnavailable):
        return "Riot's API isn't responding. Try again later."
    return str(error)


def error_title(error: TftError) -> str:
    if isinstance(error, PlayerNotFound):
        return "Player not found"
    if isinstance(error, NoGames):
        return "No games"
    if isinstance(error, RateLimited):
        return "Slow down"
    if isinstance(error, ApiUnavailable | TftNotConfigured):
        return "TFT unavailable"
    return "Can't do that"


class Tft(commands.Cog):
    group = app_commands.Group(name="tft", description="Teamfight Tactics stats")

    def __init__(self, bot) -> None:
        self.bot = bot
        self.api = RiotClient()
        self.repo = TftRepository(bot.database)
        self.service = TftService(self.api, self.repo)

    async def cog_load(self) -> None:
        lasting(self.bot, views.BOARD_KEY, self._board_page)
        if not self.api.configured:
            logger.warning("RIOT_KEY is not set; TFT commands will say so.")
        if is_live(self.bot):
            start_jobs(
                self.bot, self.refresh_names, self.refresh_ranks, self.daily_leaderboard
            )

    async def cog_unload(self) -> None:
        forget(views.BOARD_KEY)
        self.refresh_names.cancel()
        self.refresh_ranks.cancel()
        self.daily_leaderboard.cancel()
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

    # ---------------- Commands ----------------

    @group.command(name="stats", description="See a player's TFT placements and games.")
    @app_commands.describe(
        name="Riot name (without the #tag)",
        tag="Riot tag (the part after #)",
        queue="Which games to count (default: Ranked)",
        region="The player's region (default: NA)",
    )
    @app_commands.choices(
        queue=[
            app_commands.Choice(name=label, value=key)
            for key, (label, _) in rules.QUEUES.items()
        ],
        region=[app_commands.Choice(name=key.upper(), value=key) for key in REGIONS],
    )
    @app_commands.autocomplete(name=name_autocomplete, tag=tag_autocomplete)
    async def stats(
        self,
        interaction: discord.Interaction,
        name: str,
        tag: str,
        queue: app_commands.Choice[str] | None = None,
        region: app_commands.Choice[str] | None = None,
    ) -> None:
        name, tag = name.strip().lstrip("@"), tag.strip().lstrip("#")
        await interaction.response.defer()
        try:
            report = await self.service.stats(
                name,
                tag,
                region.value if region else DEFAULT_REGION,
                queue.value if queue else rules.DEFAULT_QUEUE,
            )
        except TftError as e:
            logger.info(f"[TFT] {name}#{tag} failed: {type(e).__name__}: {e}")
            await refuse(interaction, error_text(e, name, tag), error_title(e))
            return
        logger.info(
            f"[TFT] stats {report.name}#{report.tag} {report.queue}: "
            f"{report.totals.games} games, {report.missing} missing"
        )
        screen = views.TftStatsScreen(
            report,
            interaction.user.id,
            load_game=self.service.saved_game,
            refresh=self._refresh_stats,
        )
        await screen.open(interaction)

    async def _refresh_stats(
        self, screen: views.TftStatsScreen, interaction: discord.Interaction
    ) -> None:
        """The stats screen's Refresh: look the player up again (new games and
        rank), at most every REFRESH_EVERY seconds per player, whoever asks."""
        report = screen.report
        name, tag = report.name, report.tag
        cooldown = self.service.refreshes
        if not await begin_refresh(
            interaction, cooldown, screen.key, f"**{name}#{tag}**"
        ):
            return
        try:
            fresh = await self.service.stats(name, tag, report.region, report.queue)
        except TftError as e:
            logger.info(f"[TFT] refresh {name}#{tag}: {type(e).__name__}: {e}")
            if not isinstance(e, RateLimited):  # the API asked us to wait
                cooldown.clear(screen.key)  # nothing was looked up: try again
            await refuse(interaction, error_text(e, name, tag), error_title(e))
            return
        screen.update_report(fresh)
        await screen.show(interaction)

    @group.command(name="leaderboard", description="See the TFT ranked leaderboard.")
    async def leaderboard(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        view = views.LeaderboardView(await self.service.leaderboard(), interaction)
        # Kept, so it can grey out on a restart once the token has run out.
        view.message = await interaction.followup.send(
            embed=view.generate_embed(), view=view, wait=True
        )

    # ---------------- Jobs ----------------

    @tasks.loop(hours=6)
    @keep_running
    async def refresh_ranks(self) -> None:
        """Updates saved TFT players' ranks for the leaderboard."""
        if not self.api.configured:
            return
        result = await self.service.refresh_ranks()
        note(self.refresh_ranks, f"{result.updated} updated, {result.kept} kept"
             + (", stopped at Riot's rate limit" if result.stopped else ""))  # fmt: skip
        logger.info(f"[TFT] rank refresh: {result}")

    @tasks.loop(time=BOARD_AT)
    @keep_running
    async def daily_leaderboard(self) -> None:
        """Posts the TFT leaderboard every day."""
        board = await self.service.leaderboard()
        if not board:
            return
        embed, view = lasting_list(
            views.BOARD_KEY, board, views.BOARD_PER_PAGE, views.leaderboard_embed, 0
        )
        await self.bot.channels.broadcast(
            self.bot,
            channel_rules.LEADERBOARDS,
            embed,
            view=view,  # lasting items only: one view can go on every post
            event=channel_rules.TFT_BOARD,
        )

    async def _board_page(self, interaction, arg: str, page: int):
        """A page of the daily post, drawn from the leaderboard as it is now."""
        board = await self.service.leaderboard()
        return lasting_list(
            views.BOARD_KEY, board, views.BOARD_PER_PAGE, views.leaderboard_embed, page
        )

    @tasks.loop(time=NAMES_AT)
    @keep_running
    async def refresh_names(self) -> None:
        """Downloads unit, item and trait names from Community Dragon."""
        count = await self.service.refresh_names()
        logger.info(f"[TFT] refreshed {count} names")

    @refresh_names.before_loop
    async def _names_on_start(self) -> None:
        """Waits for the bot, then fills the names in if there are none yet."""
        await self.bot.wait_until_ready()
        if not await self.service.names():
            await self.refresh_names.coro(self)


async def setup(bot) -> None:
    await bot.add_cog(Tft(bot))
