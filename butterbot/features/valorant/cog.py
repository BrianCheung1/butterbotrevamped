"""/valorant stats|mmr|leaderboard, the dev remove commands, and the two loops:
the midnight leaderboard post and the 6-hour rank refresh."""

import asyncio
import os
from datetime import UTC, timedelta
from datetime import time as clock_time
from functools import partial
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import app_emojis, cache
from butterbot.core.checklist import Entry, RemoveChecklist
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.clock import utcnow
from butterbot.core.embeds import plural, relative, when
from butterbot.core.layout import begin_refresh
from butterbot.core.logger import setup_logger
from butterbot.core.lookup import find_channel
from butterbot.core.pagination import forget, lasting
from butterbot.core.replies import refuse
from butterbot.core.scheduling import (
    activity,
    finish_by,
    is_live,
    keep_running,
    note,
    start_jobs,
)
from butterbot.features.channels import rules as channel_rules
from butterbot.features.riot.accounts import following, with_account
from butterbot.features.riot.rules import Found, Link
from butterbot.features.riot.service import Game, LinkError
from butterbot.features.valorant import matchup_views, rules, views
from butterbot.features.valorant.api import (
    ApiUnavailable,
    HenrikClient,
    PlayerNotFound,
    RateLimited,
    ValorantError,
    ValorantNotConfigured,
)
from butterbot.features.valorant.matchup import MatchupService
from butterbot.features.valorant.repository import (
    GameRepository,
    LoadingMessage,
    LoadingRepository,
    PlayerRepository,
)
from butterbot.features.valorant.service import (
    REFETCH_BATCH,
    MMRReport,
    NoMatches,
    ValorantService,
    save_budget,
)

DEV_GUILD_ID = int(os.getenv("DEV_GUILD_ID"))
LEADERBOARD_CHANNEL = channel_rules.LEADERBOARDS
REFETCH_EVERY = 2  # minutes between batches of old games downloaded again
REFRESH_PAUSE = 60  # seconds between refresh batches, to leave room for commands
# A stats message keeps filling itself in for this long. Discord lets the bot
# edit a command's reply for 15 minutes.
FINISH_FOR = 13 * 60

SAVE_START_DELAY = 10 * 60  # seconds after startup before Download games first runs
PIED_CACHE = "valorant_pied"  # games read for Games pied, kept over a restart
MATCHUP_CACHE = "valorant_matchup"  # games read for /valorant matchup, the same
LISTS_CACHE = "valorant_lists"  # Download games' queue, kept over a restart
SAVE_EVERY = 5  # minutes between Download games runs (service.save_budget each)
EMOJIS = Path(__file__).with_name("emojis")  # agents, ranks, guns, π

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


def error_title(error: Exception) -> str:
    if isinstance(error, PlayerNotFound):
        return "Player not found"
    if isinstance(error, NoMatches):
        return "No matches in this period"
    if isinstance(error, RateLimited):
        return "Slow down"
    if isinstance(error, ApiUnavailable | ValorantNotConfigured):
        return "Valorant unavailable"
    return "Can't do that"


async def _answer(interaction: discord.Interaction, **send) -> discord.Message:
    """Reply, also after a defer (the form's "Save as my account" links first)."""
    if interaction.response.is_done():
        return await interaction.followup.send(wait=True, **send)
    await interaction.response.send_message(**send)
    return await interaction.original_response()


def _choices(periods: dict) -> list[app_commands.Choice[str]]:
    return [
        app_commands.Choice(name=label, value=key)
        for key, (label, _) in periods.items()
    ]


def _clean(name: str, tag: str, region: str | None) -> tuple[str, str, str | None]:
    """No region: the service uses the player's own, from their account."""
    return (
        name.strip().lstrip("@"),
        tag.strip().lstrip("#"),
        region.strip().lower() if region and region.strip() else None,
    )


class Valorant(commands.Cog):
    _screens = 0  # /valorant stats screens still loading games, for /bot-stats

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
        self._loading: set[asyncio.Task] = set()
        self._counting: asyncio.Task | None = None  # Games pied's background count
        self._save_left: int | None = None  # games the last Download games run left
        self.loading = LoadingRepository(bot.database)
        self.service = ValorantService(
            self.api, self.repo, GameRepository(bot.database)
        )
        self.matchups = MatchupService(self.repo, GameRepository(bot.database))

    async def cog_load(self) -> None:
        lasting(self.bot, views.BOARD_KEY, self._board_page)
        self.bot.riot_links.register("valorant", Game(self._find, self._open_linked))
        if not self.api.configured:
            logger.warning("VAL_KEY is not set; Valorant commands will say so.")
            return
        if not is_live(self.bot):
            return  # tests: nothing to resume, and the jobs would wait forever
        await self._restore_cache()
        start_jobs(
            self.bot, self.daily_leaderboard, self.refresh_ranks, self.upgrade_saved_games,
            self.download_games,
        )  # fmt: skip
        self._track(self._resume_loading())
        self._track(self._load_emojis())
        self._track(self._read_pied())
        self._track(self._note_queued())

    async def _note_queued(self) -> None:
        """At startup, the games the kept queue still has to download, so the
        Jobs tab shows them before the first run (which waits a while)."""
        try:
            left = await self.service.queued()
        except Exception:
            logger.exception("[VALORANT] counting the Download games queue failed")
            return
        if left:
            self._save_left = left  # the first run goes at the backlog's pace
            first = utcnow() + timedelta(seconds=SAVE_START_DELAY)
            note(self.download_games, f"{left:,} left, first run {relative(first)}")

    async def _read_pied(self) -> None:
        """Read the saved games Games pied hasn't read yet (at startup, the
        ones saved since the last stop; after a job, the ones it saved), so a
        Games pied click doesn't wait for them."""
        try:
            await self.service.read_pied()
        except Exception:
            logger.exception("[VALORANT] reading saved games for Games pied failed")
        try:  # /valorant matchup's records, from the same saved games
            await self.matchups.read()
        except Exception:
            logger.exception("[VALORANT] reading saved games for matchups failed")

    async def _load_emojis(self) -> None:
        """Find the bot's Valorant emojis, uploading the ones it doesn't have
        yet (the first start uploads all of them, which takes a few minutes).
        Until they're loaded, cards show names without icons."""
        try:
            await app_emojis.load(self.bot, EMOJIS)
        except discord.HTTPException as e:
            logger.warning(f"Valorant emojis not loaded, cards show names only: {e}")

    async def cog_unload(self) -> None:
        forget(views.BOARD_KEY)
        self.bot.riot_links.forget("valorant")
        for task in self._loading:
            task.cancel()
        if self._counting:
            self._counting.cancel()
        self.daily_leaderboard.cancel()
        self.refresh_ranks.cancel()
        self.upgrade_saved_games.cancel()
        self.download_games.cancel()
        if is_live(self.bot):
            await self._stash_cache()
        await self.api.close()

    async def _restore_cache(self) -> None:
        try:
            found = await cache.restore(self.api.cache, "valorant")
            logger.info(f"[VALORANT] {found} API answers kept from before the restart")
        except Exception as e:  # a cold cache only costs API calls
            logger.warning(f"[VALORANT] couldn't read the saved API answers: {e}")
        try:  # games read for Games pied: reading them all again takes a while
            read = self.service.load_pied(await cache.kept(PIED_CACHE))
            logger.info(f"[VALORANT] {read} games read for Games pied kept")
        except Exception as e:
            logger.warning(f"[VALORANT] couldn't read the kept Games pied games: {e}")
        try:  # games read for /valorant matchup: the same
            read = self.matchups.load(await cache.kept(MATCHUP_CACHE))
            logger.info(f"[VALORANT] {read} games read for matchups kept")
        except Exception as e:
            logger.warning(f"[VALORANT] couldn't read the kept matchup games: {e}")
        try:  # Download games' lists: reading them all again takes a while
            queued = self.service.load_lists(await cache.kept(LISTS_CACHE))
            logger.info(f"[VALORANT] {queued} games queued to save kept")
        except Exception as e:
            logger.warning(
                f"[VALORANT] couldn't read the kept Download games lists: {e}"
            )

    async def _stash_cache(self) -> None:
        """Keep rank, match-list and account answers over a restart (whole
        matches are saved in the database already, and large)."""
        try:
            await cache.stash(
                self.api.cache, "valorant", lambda key: not key.startswith("match:")
            )
        except Exception as e:
            logger.warning(f"[VALORANT] couldn't save the API answers: {e}")
        try:
            await cache.keep(PIED_CACHE, self.service.pied_data())
        except Exception as e:
            logger.warning(f"[VALORANT] couldn't keep the Games pied games: {e}")
        try:
            await cache.keep(MATCHUP_CACHE, self.matchups.data())
        except Exception as e:
            logger.warning(f"[VALORANT] couldn't keep the matchup games: {e}")
        try:
            await cache.keep(LISTS_CACHE, self.service.lists_data())
        except Exception as e:
            logger.warning(f"[VALORANT] couldn't keep the Download games lists: {e}")

    # ---------------- Linked accounts (/link) ----------------

    async def _find(self, name: str, tag: str, region: str | None) -> Found | None:
        """The account in Valorant for /link, or None if there's no such player."""
        try:
            *riot_id, region, puuid = await self.service.find_account(name, tag, region)
        except PlayerNotFound:
            return None
        except ValorantError as e:
            raise LinkError(error_text(e, name, tag)) from e
        return Found(*riot_id, puuid, region)

    async def _follow(self, link: Link | None, lookup, name: str, tag: str):
        puuid = link.valorant_puuid if link else None
        return await following(
            lookup, name, tag, puuid, self.service.renamed, PlayerNotFound
        )

    async def _open_linked(self, interaction: discord.Interaction, link: Link) -> None:
        """A linked player's stats (a /profile button, the right-click menu)."""
        await self._stats(
            interaction, link.name, link.tag, link.valorant_region,
            rules.DEFAULT_PERIOD,
        )  # fmt: skip

    async def _open_from_board(
        self, entry: dict, interaction: discord.Interaction
    ) -> None:
        """The Stats button on a leaderboard lookup: that player's stats, as a
        new message for whoever pressed it."""
        await self._stats(
            interaction, entry["name"], entry["tag"], entry.get("region"),
            rules.DEFAULT_PERIOD,
        )  # fmt: skip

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
            name, current, _ = _clean(name, current, None)
            tags = await self.repo.search_tags(name, current)
        except Exception as e:
            logger.warning(f"Tag autocomplete failed: {e}")
            return []
        return [app_commands.Choice(name=t, value=t) for t in tags]

    # ---------------- Commands ----------------

    @group.command(name="stats", description="See a player's Competitive stats.")
    @app_commands.describe(
        name="Riot name (without the #tag); leave empty for your linked account",
        tag="Riot tag (the part after #)",
        time="Which matches to count (default: this act)",
        region="Region: na, eu, ap, kr, latam or br (default: the player's own)",
    )
    @app_commands.choices(time=_choices(rules.PERIODS))
    @app_commands.autocomplete(name=name_autocomplete, tag=tag_autocomplete)
    async def stats(
        self,
        interaction: discord.Interaction,
        name: str | None = None,
        tag: str | None = None,
        time: app_commands.Choice[str] | None = None,
        region: str | None = None,
    ) -> None:
        _, _, region = _clean("", "", region)
        period = time.value if time else rules.DEFAULT_PERIOD

        async def run(answered, name, tag, region, link) -> None:
            await self._stats(answered, name, tag, region, period, link)

        await with_account(
            interaction, self.bot.riot_links, "valorant", name, tag, region, run
        )

    async def _stats(
        self,
        interaction: discord.Interaction,
        name: str,
        tag: str,
        region: str | None,
        period: str,
        link: Link | None = None,
    ) -> None:
        # Show the loading screen at once; the match list takes a few seconds.
        message = await _answer(
            interaction, embed=views.starting_embed(name, tag, period)
        )
        try:
            report = await self._follow(
                link,
                lambda n, t: self.service.stats(n, t, region, period),
                name,
                tag,
            )
        except ValorantError as e:
            logger.info(f"[VALORANT] {name}#{tag} failed: {type(e).__name__}: {e}")
            await refuse(interaction, error_text(e, name, tag), error_title(e))
            return
        logger.info(
            f"[VALORANT] stats {report.name}#{report.tag} {period}: "
            f"{report.loaded}/{report.expected} games, "
            f"{report.details_loaded}/{report.details_expected} detailed, "
            f"source={report.source}"
        )
        if link is not None:
            await self.bot.riot_links.seen(
                link,
                "valorant",
                Found(report.name, report.tag, report.puuid, report.region),
            )
        loading = report.more_to_load
        view = self._stats_view(report, interaction.user.id, loading)
        view.message = message
        await view.update()  # the loading embed becomes the screen
        if loading and not view.gone:
            await self._keep_loading(view, interaction)
        self._count_later()  # it may have downloaded games

    async def _keep_loading(
        self, view: views.StatsScreen, interaction: discord.Interaction
    ) -> None:
        """Load the rest of the screen's games in the background, remembered
        with this interaction's token in case the bot restarts meanwhile."""
        report = view.report
        entry = LoadingMessage(
            view.message.id, interaction.channel_id, interaction.token,
            view.owner_id, report.name, report.tag, report.region, report.period,
            utcnow(),
        )  # fmt: skip
        await self.loading.add(entry)
        self._track(self._run_loading(view, entry, FINISH_FOR))

    def _count_later(self) -> None:
        """Count Games pied again in the background after a change (new or
        removed players, downloaded games), once at a time: a click then
        finds it counted. While one runs another isn't started; a change it
        missed is counted on the next click (pi_board checks what changed)."""
        if self._counting is None or self._counting.done():
            self._counting = asyncio.create_task(self._read_pied())

    def _track(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._loading.add(task)
        task.add_done_callback(self._loading.discard)

    async def _run_loading(self, view, entry: LoadingMessage, seconds: float) -> None:
        """_finish_loading, then forget the message. A shutdown cancels this
        before the message is forgotten, so the next start picks it up."""
        self._count_screens(+1)
        try:
            await self._finish_loading(
                view, entry.name, entry.tag, entry.region, entry.period, seconds
            )
        except Exception:
            logger.exception(f"[VALORANT] loading {entry.name}#{entry.tag} failed")
        finally:
            self._count_screens(-1)
        await self.loading.remove(entry.message_id)

    def _stats_view(self, report, owner_id, loading: bool) -> views.StatsScreen:
        return views.StatsScreen(
            report,
            owner_id,
            loading=loading,
            load_game=self.service.saved_game,
            refresh=self._refresh_stats,
        )

    async def _refresh_stats(
        self, screen: views.StatsScreen, interaction: discord.Interaction
    ) -> None:
        """The stats screen's Refresh: read the match list and rank again (at
        most every REFRESH_EVERY seconds per player, whoever asks), then load
        any new games in the background like the command does."""
        report = screen.report
        name, tag = report.name, report.tag
        cooldown = self.service.refreshes
        if not await begin_refresh(
            interaction, cooldown, screen.key, f"**{name}#{tag}**"
        ):
            return
        try:
            fresh = await self.service.stats(
                name, tag, report.region, report.period, fresh=True
            )
        except ValorantError as e:
            logger.info(f"[VALORANT] refresh {name}#{tag}: {type(e).__name__}: {e}")
            if not isinstance(e, RateLimited):  # the API asked us to wait
                cooldown.clear(screen.key)  # nothing was looked up: try again
            await refuse(interaction, error_text(e, name, tag), error_title(e))
            return
        loading = fresh.more_to_load
        screen.update_report(fresh, loading)
        await screen.show(interaction)
        # Edit through this click from now on: the command's token runs out
        # 15 minutes after the command, and loading may outlast it.
        screen.message = await interaction.original_response()
        if loading:
            await self._keep_loading(screen, interaction)

    def _count_screens(self, change: int) -> None:
        """Keep /bot-stats' count of stats screens still loading games."""
        self._screens += change
        n = self._screens
        activity(
            "Valorant stats loading",
            f"{n} screen{'s' if n != 1 else ''} still downloading games" if n else None,
        )

    async def _resume_loading(self) -> None:
        """After a restart: carry on loading messages that were still loading,
        or, if Discord no longer lets us update them that way, show what's
        loaded instead of a stale "updates by itself"."""
        await self.bot.wait_until_ready()
        for entry in await self.loading.all():
            age = (utcnow() - entry.started_at).total_seconds()
            for step in (self._resume, self._close_stale):
                if step == self._resume and age >= FINISH_FOR - 30:
                    continue
                try:
                    if await step(entry, age):
                        break
                except Exception as e:
                    logger.info(
                        f"[VALORANT] couldn't {step.__name__.strip('_')} "
                        f"{entry.name}#{entry.tag}: {type(e).__name__}: {e}"
                    )
            else:
                await self.loading.remove(entry.message_id)

    async def _resume(self, entry: LoadingMessage, age: float) -> bool:
        """Carry on through the command's reply token. True: it's in hand."""
        webhook = discord.Webhook.partial(
            self.bot.application_id, entry.token, client=self.bot
        )
        try:
            message = await webhook.fetch_message(entry.message_id)
        except discord.HTTPException:
            return False
        report = await self.service.stats(
            entry.name, entry.tag, entry.region, entry.period
        )
        loading = report.more_to_load
        view = self._stats_view(report, entry.owner_id, loading)
        view.message = message
        await view.update()
        logger.info(f"[VALORANT] resumed loading {entry.name}#{entry.tag}")
        if loading:
            self._track(self._run_loading(view, entry, FINISH_FOR - age))
        else:
            await self.loading.remove(entry.message_id)
        return True

    async def _close_stale(self, entry: LoadingMessage, age: float) -> None:
        """Too old to keep loading (or resuming failed): show the final state
        through the channel. Works in servers the bot is in; DMs of the user
        app can't be reached. Returns None: the entry is forgotten either way."""
        channel = await find_channel(self.bot, entry.channel_id)
        message = await channel.fetch_message(entry.message_id)
        report = await self.service.stats(
            entry.name, entry.tag, entry.region, entry.period
        )
        view = self._stats_view(report, entry.owner_id, False)
        view.message = message
        await view.update()
        logger.info(f"[VALORANT] closed stale loading message {entry.name}#{entry.tag}")

    async def _finish_loading(
        self, view, name, tag, region, period, seconds: float = FINISH_FOR
    ) -> None:
        """Load the rest of a big lookup in the background (lower priority than
        people's commands, waiting for the API limit instead of failing) and
        edit the message after each pass, until the period is complete."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        report = view.report
        shown = (report.loaded, report.details_loaded)
        while loop.time() < deadline:
            try:
                report = await asyncio.wait_for(
                    self.service.stats(name, tag, region, period, background=True),
                    timeout=max(1.0, deadline - loop.time()),
                )
            except (ValorantError, TimeoutError) as e:
                logger.info(f"[VALORANT] finishing {name}#{tag}: {type(e).__name__}")
                break
            done = report.complete or report.source != "live"
            progress = (report.loaded, report.details_loaded)
            stuck = progress == shown and not done
            shown = progress
            view.update_report(report, loading=not (done or stuck))
            try:
                await view.update()  # greyed out if the screen timed out
            except discord.HTTPException as e:
                logger.info(f"[VALORANT] couldn't update {name}#{tag}: {e}")
                return
            if view.gone:  # the message was deleted: stop loading for it
                return
            if done or stuck:
                logger.info(
                    f"[VALORANT] {name}#{tag} finished loading: "
                    f"{report.loaded}/{report.expected} games, "
                    f"{report.details_loaded}/{report.details_expected} detailed, "
                    f"complete={done}"
                )
                return
        if view.loading:  # out of time: show what loaded, or "try again"
            view.update_report(report, loading=False)
            try:
                await view.update()
            except discord.HTTPException:
                pass

    @group.command(
        name="matchup",
        description="Pick your team, map and agents to see their records together.",
    )
    async def matchup(self, interaction: discord.Interaction) -> None:
        async def run(answered, name, tag, region, link) -> None:
            await self._matchup(answered, name, tag, link)

        await with_account(
            interaction, self.bot.riot_links, "valorant", None, None, None, run
        )

    async def _matchup(
        self, interaction: discord.Interaction, name: str, tag: str, link: Link | None
    ) -> None:
        if not interaction.response.is_done():
            await interaction.response.defer()  # the first read can take a moment
        played = await self.matchups.read()
        names = self.matchups.names
        me = link.valorant_puuid if link and link.valorant_puuid in names else None
        me = me or next(
            (p for p, (n, t) in names.items()
             if (n.lower(), t.lower()) == (name.lower(), tag.lower())),
            None,
        )  # fmt: skip
        if me is None or not played.get(me):
            await refuse(interaction, matchup_views.not_tracked_text(name, tag))
            return
        panel = matchup_views.MatchupPanel(interaction.user.id, me, played, names)
        await panel.open(interaction)

    @group.command(name="mmr", description="See a player's rank and recent RR changes.")
    @app_commands.describe(
        name="Riot name (without the #tag); leave empty for your linked account",
        tag="Riot tag (the part after #)",
        time="How far back to look (default: last 8 hours)",
        region="Region: na, eu, ap, kr, latam or br (default: the player's own)",
    )
    @app_commands.choices(time=_choices(rules.MMR_PERIODS))
    @app_commands.autocomplete(name=name_autocomplete, tag=tag_autocomplete)
    async def mmr(
        self,
        interaction: discord.Interaction,
        name: str | None = None,
        tag: str | None = None,
        time: app_commands.Choice[str] | None = None,
        region: str | None = None,
    ) -> None:
        _, _, region = _clean("", "", region)
        period = time.value if time else rules.DEFAULT_MMR_PERIOD

        async def run(answered, name, tag, region, link) -> None:
            await self._mmr(answered, name, tag, region, period, link)

        await with_account(
            interaction, self.bot.riot_links, "valorant", name, tag, region, run
        )

    async def _mmr(
        self,
        interaction: discord.Interaction,
        name: str,
        tag: str,
        region: str | None,
        period: str,
        link: Link | None,
    ) -> None:
        if not interaction.response.is_done():
            await interaction.response.defer()
        report = await self._mmr_or_refuse(
            interaction, name, tag, region, period, link=link
        )
        if isinstance(report, Exception):
            return
        if link is not None:
            await self.bot.riot_links.seen(
                link, "valorant", Found(report.name, report.tag, None, region)
            )
        screen = views.MMRScreen(report, interaction.user.id, region, self._refresh_mmr)
        file = await screen.chart()
        await screen.open(interaction, **({"file": file} if file else {}))
        self._count_later()  # a new or renamed player: count again

    async def _mmr_or_refuse(
        self, interaction, name, tag, region, period, fresh: bool = False, link=None
    ) -> MMRReport | Exception:
        """The lookup, or the error after telling the player privately."""
        try:
            report = await self._follow(
                link,
                lambda n, t: self.service.mmr(n, t, region, period, fresh=fresh),
                name,
                tag,
            )
        except ValorantError as e:
            logger.info(f"[VALORANT] {name}#{tag} failed: {type(e).__name__}: {e}")
            await refuse(interaction, error_text(e, name, tag), error_title(e))
            return e
        except ValueError as e:  # the API answered without a current rank
            logger.warning(f"Odd MMR data for {name}#{tag}: {e}")
            await refuse(
                interaction, f"Couldn't read **{name}#{tag}**'s rank.", "No rank data"
            )
            return e
        logger.info(f"[VALORANT] {name}#{tag}: {report.rank.name} {report.rank.rr} RR")
        return report

    async def _refresh_mmr(
        self, screen: views.MMRScreen, interaction: discord.Interaction
    ) -> None:
        """The screen's Refresh: look the player up again, at most every
        REFRESH_EVERY seconds whoever asks (the API key's minute is shared)."""
        name, tag = screen.report.name, screen.report.tag
        cooldown = self.service.refreshes
        if not await begin_refresh(
            interaction, cooldown, screen.key, f"**{name}#{tag}**"
        ):
            return
        report = await self._mmr_or_refuse(
            interaction, name, tag, screen.region, screen.period, fresh=True
        )
        if isinstance(report, Exception):
            if not isinstance(report, RateLimited):  # the API asked us to wait
                cooldown.clear(screen.key)  # nothing was looked up: try again
            return
        await screen.reload(interaction, report)
        # Edit through this click from now on (its token is newer), as stats does.
        screen.message = await interaction.original_response()

    @group.command(
        name="leaderboard", description="See the server's Valorant leaderboard."
    )
    @app_commands.describe(
        name="Riot name, to find one player's position",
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
        if name and tag:
            name, tag, _ = _clean(name, tag, None)
            key = (name.lower(), tag.lower())
            for entry in board:
                if (entry["name"].lower(), entry["tag"].lower()) == key:
                    card = views.PlacementCard(
                        entry,
                        len(board),
                        await self.service.pi_board(),
                        partial(self._open_from_board, entry),
                    )
                    await card.open(interaction)
                    return
            await refuse(
                interaction,
                f"**{name}#{tag}** isn't on the leaderboard. "
                "Use `/valorant mmr` to add them.",
                "Not on the leaderboard",
            )
            return
        screen = views.LeaderboardScreen(board, interaction, self.service.pi_board)
        await screen.open(interaction)

    @app_commands.command(
        name="valorant-remove",
        description="Remove players from the Valorant leaderboard.",
    )
    @app_commands.guilds(DEV_GUILD_ID)
    @app_commands.check(is_owner_or_mod_check)
    async def remove(self, interaction: discord.Interaction) -> None:
        board = await self.service.leaderboard()
        entries = [
            Entry(f"{p['name']}#{p['tag']}".lower(), views.player(p["name"], p["tag"]),
                  f"{p['rank']} • {p['elo']} RR")
            for p in board
        ]  # fmt: skip

        async def remove(keys: list[str]) -> list[str]:
            players = [tuple(k.rsplit("#", 1)) for k in keys]
            removed = await self.service.remove(players)
            logger.info(f"[VALORANT] {interaction.user.id} removed {removed}")
            self._count_later()  # count the boards without them
            return [f"{n}#{t}" for n, t in removed]

        panel = RemoveChecklist(
            interaction.user.id, "Remove from the Valorant leaderboard", entries, remove
        )
        await panel.open(interaction, ephemeral=True)

    # ---------------- Loops ----------------

    @tasks.loop(time=clock_time(0, 0, tzinfo=UTC))
    @keep_running
    async def daily_leaderboard(self) -> None:
        """Posts the Valorant leaderboard every day."""
        await self.bot.channels.broadcast(
            self.bot,
            LEADERBOARD_CHANNEL,
            await self._board_page(None, "", 0),  # lasting items only
            event=channel_rules.VALORANT_BOARD,
        )

    async def _board_page(self, interaction, arg: str, page: int):
        """A page of the daily post, drawn from the leaderboard as it is now."""
        return views.board_post(await self.service.leaderboard(), page)

    @tasks.loop(hours=6)
    @keep_running
    async def refresh_ranks(self) -> None:
        """Updates saved players' ranks for the leaderboard and autocomplete
        (Download games saves their games)."""
        result = await self.service.refresh(pause=REFRESH_PAUSE)
        if result.updated or result.removed:  # names may have changed
            await self._read_pied()
        note(
            self.refresh_ranks,
            f"Updated **{plural(result.updated, 'rank')}**"
            + (" (paused: the API is busy)" if result.rate_limited else ""),
        )

    @tasks.loop(minutes=REFETCH_EVERY)
    @keep_running
    async def upgrade_saved_games(self) -> None:
        """Downloads old saved games again for their full round data; stops
        once every one has been checked."""
        result = await self.service.refetch_old_games()
        if result.saved or result.failed:
            logger.info(f"[VALORANT] refetched old games: {result}")
        if result.saved:
            await self._read_pied()  # they have round logs now
        if result.total:  # 0: no saved games at all
            done = result.total - result.waiting
            note(
                self.upgrade_saved_games,
                f"**{done} of {result.total}** saved games checked for round data"
                + (
                    ", done "
                    + when(
                        finish_by(
                            result.waiting,
                            REFETCH_BATCH,
                            timedelta(minutes=REFETCH_EVERY),
                        )
                    )
                    if result.waiting
                    else ""
                )
                + (" (paused: the API is busy)" if result.rate_limited else ""),
            )
        if not result.left:
            self.upgrade_saved_games.stop()  # all done; new games already have them

    @tasks.loop(minutes=SAVE_EVERY)
    @keep_running
    async def download_games(self) -> None:
        """Downloads leaderboard players' unsaved games in full, newest first
        (their lists read every 6 hours, a new player's right away), for
        /valorant stats, Games pied and older acts."""
        result = await self.service.save_leaderboard_games(
            budget=save_budget(self._save_left)
        )
        if not result.rate_limited or result.saved:
            self._save_left = result.left
        if result.saved:
            logger.info(f"[VALORANT] save games: {result}")
            await self._read_pied()
        if result.rate_limited and not result.saved:
            text = "Paused: the API is busy, so it tries again next run"
        else:
            text = f"Saved **{plural(result.saved, 'game')}**" + (
                f", {result.left:,} left, done "
                + when(
                    finish_by(
                        result.left,
                        save_budget(result.left),
                        timedelta(minutes=SAVE_EVERY),
                    )
                )
                if result.left
                else ", all done for now"
            )
        note(self.download_games, text)

    @download_games.before_loop
    async def _after_startup_jobs(self) -> None:
        """Start a while after the bot is up: the startup jobs use the API
        first, and reading every list then hits its limit."""
        await self.bot.wait_until_ready()
        await asyncio.sleep(SAVE_START_DELAY)

    @daily_leaderboard.before_loop
    @refresh_ranks.before_loop
    @upgrade_saved_games.before_loop
    async def _wait_until_ready(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot) -> None:
    await bot.add_cog(Valorant(bot))
