"""/tft stats and /tft leaderboard, and three jobs: unit, item and trait names
from Community Dragon, the 6-hour rank refresh and the midnight leaderboard post."""

import asyncio
from datetime import UTC
from datetime import time as clock_time
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import app_emojis, background, cache, layout
from butterbot.core import lasting as lasting_screens
from butterbot.core.checklist import Entry, RemoveChecklist
from butterbot.core.checks import DEV_GUILD, DEV_MOD_TAG, is_owner_or_mod_check
from butterbot.core.layout import begin_refresh
from butterbot.core.logger import setup_logger
from butterbot.core.pagination import forget, lasting
from butterbot.core.replies import refuse
from butterbot.core.scheduling import is_live, keep_running, note, start_jobs
from butterbot.features.channels import rules as channel_rules
from butterbot.features.riot.accounts import following, with_account
from butterbot.features.riot.rules import Found, Link
from butterbot.features.riot.service import Game, LinkError
from butterbot.features.tft import rules, views
from butterbot.features.tft.api import (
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

EMOJIS = Path(__file__).with_name("emojis")  # rank emblems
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
        self._emojis: asyncio.Task | None = None  # loading the rank emblems

    async def cog_load(self) -> None:
        lasting(self.bot, views.BOARD_KEY, self._board_page)
        lasting_screens.register(self.bot, views.LIST_KEY, self._list_page)
        self.bot.riot_links.register("tft", Game(self._find, self._open_linked))
        if not self.api.configured:
            logger.warning("RIOT_KEY is not set; TFT commands will say so.")
        if is_live(self.bot):
            try:
                found = await cache.restore(self.api.cache, "tft")
                logger.info(f"[TFT] {found} API answers kept from before the restart")
            except Exception as e:  # a cold cache only costs API calls
                logger.warning(f"[TFT] couldn't read the saved API answers: {e}")
            start_jobs(
                self.bot, self.refresh_names, self.refresh_ranks, self.daily_leaderboard
            )
            self._emojis = background.run(self._load_emojis(), "TFT rank emojis")

    async def _load_emojis(self) -> None:
        """Find the bot's TFT rank emojis, uploading any it doesn't have yet.
        Until they're loaded, cards show rank names without emblems."""
        try:
            await app_emojis.load(self.bot, EMOJIS)
        except discord.HTTPException as e:
            logger.warning(f"TFT emojis not loaded, cards show names only: {e}")

    async def cog_unload(self) -> None:
        forget(views.BOARD_KEY)
        lasting_screens.forget(views.LIST_KEY)
        self.bot.riot_links.forget("tft")
        if self._emojis:
            self._emojis.cancel()
        self.refresh_names.cancel()
        self.refresh_ranks.cancel()
        self.daily_leaderboard.cancel()
        if is_live(self.bot):
            try:
                await cache.stash(self.api.cache, "tft")
            except Exception as e:
                logger.warning(f"[TFT] couldn't save the API answers: {e}")
        await self.api.close()

    # ---------------- Linked accounts (/link) ----------------

    async def _find(self, name: str, tag: str, region: str | None) -> Found | None:
        """The account in TFT for /link, or None if there's no such player."""
        region = region if region in REGIONS else None
        try:
            *riot_id, region, puuid = await self.service.find_account(name, tag, region)
        except PlayerNotFound:
            return None
        except TftError as e:
            raise LinkError(error_text(e, name, tag)) from e
        return Found(*riot_id, puuid, region)

    async def _follow(self, link: Link | None, lookup, name: str, tag: str):
        puuid = link.tft_puuid if link else None
        return await following(
            lookup, name, tag, puuid, self.service.renamed, PlayerNotFound
        )

    async def _open_linked(self, interaction: discord.Interaction, link: Link) -> None:
        """A linked player's TFT stats (a /profile button)."""
        await self._stats(
            interaction, link.name, link.tag, link.tft_region, rules.DEFAULT_QUEUE
        )

    # ---------------- Autocomplete ----------------

    async def name_autocomplete(self, interaction: discord.Interaction, current: str):
        try:
            names = await self.repo.search_names(current.strip().lstrip("@"))
        except Exception as e:  # autocomplete must never raise
            logger.warning(f"Name autocomplete failed: {e}")
            return []
        return [app_commands.Choice(name=n, value=n) for n in names]

    async def tag_autocomplete(self, interaction: discord.Interaction, current: str):
        name = getattr(interaction.namespace, "name", None)
        if not name:
            return []
        try:
            tags = await self.repo.search_tags(
                name.strip().lstrip("@"), current.strip().lstrip("#")
            )
        except Exception as e:
            logger.warning(f"Tag autocomplete failed: {e}")
            return []
        return [app_commands.Choice(name=t, value=t) for t in tags]

    # ---------------- Commands ----------------

    @group.command(name="stats", description="See a player's TFT placements and games.")
    @app_commands.describe(
        name="Riot name (without the #tag); leave empty for your linked account",
        tag="Riot tag (the part after #)",
        queue="Which games to count (default: Ranked)",
        region="The player's region (default: where they were last found, else NA)",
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
        name: str | None = None,
        tag: str | None = None,
        queue: app_commands.Choice[str] | None = None,
        region: app_commands.Choice[str] | None = None,
    ) -> None:
        picked = queue.value if queue else rules.DEFAULT_QUEUE

        async def run(answered, name, tag, region, link) -> None:
            await self._stats(answered, name, tag, region, picked, link)

        await with_account(
            interaction, self.bot.riot_links, "tft", name, tag,
            region.value if region else None, run, "/tft stats",
        )  # fmt: skip

    async def _stats(
        self,
        interaction: discord.Interaction,
        name: str,
        tag: str,
        region: str | None,
        queue: str,
        link: Link | None = None,
    ) -> None:
        if not interaction.response.is_done():
            await interaction.response.defer()
        region = region if region in REGIONS else None  # None: the player's saved one
        try:
            report = await self._follow(
                link, lambda n, t: self.service.stats(n, t, region, queue), name, tag
            )
        except TftError as e:
            logger.info(f"[TFT] {name}#{tag} failed: {type(e).__name__}: {e}")
            await refuse(interaction, error_text(e, name, tag), error_title(e))
            return
        logger.info(
            f"[TFT] stats {report.name}#{report.tag} {report.queue}: "
            f"{report.totals.games} games, {report.missing} missing"
        )
        if link is not None:
            await self.bot.riot_links.seen(
                link, "tft", Found(report.name, report.tag, report.puuid, report.region)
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
    @app_commands.describe(
        name="Riot name, to find one player's place",
        tag="Riot tag (needed with name)",
    )
    @app_commands.autocomplete(name=name_autocomplete, tag=tag_autocomplete)
    async def leaderboard(
        self,
        interaction: discord.Interaction,
        name: str | None = None,
        tag: str | None = None,
    ) -> None:
        if bool(name) != bool(tag):
            await refuse(
                interaction,
                "Give both `name` and `tag` to find one player, "
                "or neither to see the whole leaderboard.",
                "Name and tag needed",
            )
            return
        await interaction.response.defer()
        board = await self.service.leaderboard()
        user = interaction.user.id
        if name and tag:
            name, tag = name.strip().lstrip("@"), tag.strip().lstrip("#")
            key = (name.lower(), tag.lower())
            for entry in board:
                if (entry["name"].lower(), entry["tag"].lower()) == key:
                    await interaction.followup.send(
                        view=views.placement_card(entry, entry["place"], len(board))
                    )
                    return
            await refuse(
                interaction,
                f"**{name}#{tag}** isn't on the ranked leaderboard. "
                "Use `/tft stats` to add them (only ranked players are listed).",
                "Not on the leaderboard",
            )
            return
        await interaction.followup.send(view=views.leaderboard_post(board, user, 0))

    async def _list_page(self, interaction, owner: int, state: str):
        """A /tft leaderboard page turned, maybe after a restart."""
        board = await self.service.leaderboard()
        return views.leaderboard_post(board, owner, layout.page_number(state))

    @app_commands.command(
        name="tft-remove",
        description=DEV_MOD_TAG + "Remove players from the TFT leaderboard.",
    )
    @app_commands.guilds(DEV_GUILD)
    @app_commands.check(is_owner_or_mod_check)
    async def remove(self, interaction: discord.Interaction) -> None:
        players = sorted(await self.repo.players(), key=lambda p: p["key"])
        entries = [
            Entry("#".join(p["key"]), views.player(p["name"], p["tag"]),
                  f"{p['rank']} • {p['lp']} LP" if p["rank"] else "Unranked")
            for p in players
        ]  # fmt: skip

        async def remove(keys: list[str]) -> list[str]:
            gone = await self.repo.delete_players(
                [tuple(k.rsplit("#", 1)) for k in keys]
            )
            logger.info(f"[TFT] {interaction.user.id} removed {gone}")
            return ["#".join(k) for k in gone]

        panel = RemoveChecklist(
            interaction.user.id, "Remove from the TFT leaderboard", entries, remove
        )
        await panel.open(interaction, ephemeral=True)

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
        await self.bot.channels.broadcast(
            self.bot,
            channel_rules.LEADERBOARDS,
            views.board_post(board, 0),  # lasting items only
            event=channel_rules.TFT_BOARD,
        )

    async def _board_page(self, interaction, arg: str, page: int):
        """A page of the daily post, drawn from the leaderboard as it is now."""
        return views.board_post(await self.service.leaderboard(), page)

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
