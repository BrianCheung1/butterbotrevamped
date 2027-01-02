"""Valorant lookups, the leaderboard and the background rank refresh."""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from butterbot.core.clock import utcnow
from butterbot.core.cooldown import Cooldown
from butterbot.core.logger import setup_logger
from butterbot.core.places import placed
from butterbot.features.valorant import rounds, rules
from butterbot.features.valorant.api import (
    HISTORY_SIZE,
    LATER,
    LIVE_PAGE_SIZE,
    NOW,
    ApiUnavailable,
    HenrikClient,
    PlayerNotFound,
    RateLimited,
    ValorantError,
)
from butterbot.features.valorant.repository import (
    GameRepository,
    PlayerRepository,
    SyncState,
)

logger = setup_logger("Valorant")

DETAILED_MATCHES = 15  # match details for the stored-list fallback
# New games downloaded before the first answer, then per background pass (each
# pass updates the message). A game costs about 1 request the first time anyone
# downloads it; after that it's saved for everyone in it.
FIRST_NEW_GAMES = 0  # the first answer only reads the lists: it's quick
PASS_NEW_GAMES = 10  # one page: the message updates about every 30-40 s
# In a block of 10, download the whole page (1 + up to 10 requests) when at least
# this many are missing; otherwise fetch the missing games one by one (2 each).
PAGE_WHEN_MISSING = 6
LIST_CHUNKS = 5  # Riot list requests (20 ids each) per lookup or pass
MAX_LIST_READS = 10  # list requests per lookup, to find where the period starts
REFRESH_AFTER_HOURS = 2
# /valorant leaderboard name tag asks for a rank older than this again (the
# lookup and a second one soon after share the answer saved by the first).
LOOKUP_FRESH = timedelta(minutes=5)
# A Refresh button may look the same player up again this often (shared by
# everyone): a refresh costs about 5 of the key's 30 calls a minute.
REFRESH_EVERY = 120
REFRESH_BATCH = 5
REFETCH_BATCH = 10  # old games downloaded again per run, for rounds and guns
# The "Download games" job (every few minutes, in the cog) downloads leaderboard
# players' unsaved games in full, newest first from one queue across everyone
# (2 requests each, in the background), so /valorant stats, Games pied and
# older acts have them ready: SAVE_GAMES a run, about 27% of a 30-a-minute
# key every 5 minutes.
SAVE_GAMES = 20
# While a big backlog waits (over BACKLOG_AT games), twice as many a run:
# 80 requests every 5 minutes, about 53% of the key, until it's down to size.
BACKLOG_GAMES = 40
BACKLOG_AT = 500
# The queue's lists, read for each player this often (and for a player new to
# the leaderboard on the next run): HenrikDev's stored list (years of games,
# one request) and the top of Riot's match list (the newest games even when
# HenrikDev's store is behind, usually one request).
LISTS_EVERY = timedelta(hours=6)


def save_budget(left: int | None) -> int:
    """Games the next Download games run downloads, from how many the last run
    left (None: no run yet, and the first reads every list)."""
    return BACKLOG_GAMES if left is not None and left > BACKLOG_AT else SAVE_GAMES


STORED_LIST_TRIES = 3  # 429s in a row before a stored list waits for the next run


class NoMatches(ValorantError):
    """Nothing to show; the message is shown to the user."""


@dataclass
class StatsReport:
    name: str
    tag: str
    puuid: str | None
    season: str | None  # the act code, for period "act"
    period: str
    matches: list[dict]  # v1 stored matches in the period, newest first
    totals: rules.Totals
    details: dict[str, rules.MatchDetail]  # match id -> parsed details
    latest_details: dict | None  # raw v2 match for the scoreboard
    rank: rules.Rank | None = None
    details_skipped: bool = False  # rate limited: no first bloods or placements
    latest_detail: rules.MatchDetail | None = None  # first bloods for latest_details
    source: str = "live"  # live, saved (API busy, saved matches) or stored
    # Progress. expected: games in the period (None while the list is still
    # being read). The totals are only shown once every one of them is loaded.
    expected: int | None = None
    details_expected: int = 0  # games that get first bloods: every game
    failed: int = 0  # games that couldn't be downloaded
    expected_exact: bool = True  # False: "up to" expected (act start not found)
    region: str = rules.DEFAULT_REGION
    # The act running now (newest saved game of anyone's), when it isn't
    # `season`: the player hasn't played this act, so "act" shows their last.
    current_act: str | None = None
    _breakdowns: dict = field(default_factory=dict, repr=False, compare=False)

    @property
    def loaded(self) -> int:
        return len(self.matches)

    @property
    def totals_complete(self) -> bool:
        return (
            self.expected is not None
            and self.expected_exact
            and self.loaded >= self.expected
        )

    @property
    def details_loaded(self) -> int:
        return sum(
            (m.get("meta") or {}).get("id") in self.details
            for m in self.matches[: self.details_expected]
        )

    @property
    def complete(self) -> bool:
        if self.source != "live":  # stored or saved: nothing more will load
            return True
        return self.totals_complete and self.details_loaded >= self.details_expected

    @property
    def more_to_load(self) -> bool:
        """Games are still downloading: the screen keeps filling itself in."""
        return not self.complete and self.source == "live"

    def breakdown(self, key, matches: list[dict] | None = None) -> dict:
        """Totals for each map or agent (key: rules.map_of or agent_of), most
        played first, over `matches` (default: the whole period, worked out
        once: a report doesn't change)."""
        if matches is None and key in self._breakdowns:
            return self._breakdowns[key]
        groups = rules.group(self.matches if matches is None else matches, key)
        out = {
            k: rules.totals(ms, self.details, self.puuid) for k, ms in groups.items()
        }
        if matches is None:
            self._breakdowns[key] = out
        return out


@dataclass
class MMRReport:
    name: str
    tag: str
    period: str
    rank: rules.Rank
    summary: rules.MMRSummary | None
    history: list[dict] | None = None  # every known match, newest first


@dataclass
class RefreshResult:
    updated: int = 0
    removed: int = 0
    kept: int = 0  # API errors: left alone for next time
    skipped: int = 0
    rate_limited: bool = False


@dataclass
class PiBoard:
    rows: list[dict]  # pied leaderboard players, most games pied first
    read: int  # their games the bot has downloaded (and counted)
    known: int  # their games it knows of: downloaded, or on their match lists
    act: str | None = None  # the act running now ("e11a6"), if any game says
    act_rows: list[dict] = field(default_factory=list)  # the same, this act only
    act_read: int = 0  # their games read from this act
    since: str | None = None  # the oldest game counted (API time)
    # The other score lines (rounds.MARKS: "blaze", "zero"): their rows all
    # time and this act, like rows and act_rows; also the Openers boards
    # ("fb", "fd": rows with "count", "rounds" and "rate") and the MVP boards
    # ("mvp", "bottom", "last": rows with "count", "games" and "rate")
    others: dict[str, tuple[list[dict], list[dict]]] = field(default_factory=dict)

    def ranked(self, mark: str, this_act: bool) -> list[dict]:
        """A score line's rows (each has "count" and "exact"), this act or
        all time."""
        rows, act_rows = (
            (self.rows, self.act_rows)
            if mark == "pi"
            else self.others.get(mark, ([], []))
        )
        return act_rows if this_act else rows


@dataclass
class SaveRun:
    saved: int = 0  # games downloaded and saved this run
    left: int = 0  # games still to download
    lists: int = 0  # players whose lists were read this run
    rate_limited: bool = False


@dataclass
class RefetchResult:
    saved: int = 0
    failed: int = 0  # HenrikDev couldn't serve them: kept as they were
    left: bool = False  # more old games after this batch
    rate_limited: bool = False
    waiting: int = 0  # old games still to download, after this batch
    total: int = 0  # all saved games


@dataclass
class Plan:
    ids: list[str]  # the period's games, newest first
    covered: bool  # the list reaches the start of the period
    position: dict[str, int]  # id -> position in Riot's list (for pages)
    exact: bool = True  # False: the act's start isn't found yet, ids is a ceiling


@dataclass
class Sync:
    records: list[dict]  # the player's loaded games in the period, newest first
    latest: dict | None  # the newest game, if fully downloaded, for the scoreboard
    expected: int | None
    details_expected: int
    failed: int
    source: str  # live, or saved (the API couldn't be reached)
    exact: bool = True


def _plan(
    listed: list[tuple[str, str]],
    list_end: bool,
    stored: dict[str, dict],
    seasons: dict[str, str | None],
    period: str,
    since: str | None,
) -> Plan:
    """Which games are in the period. Riot's list first; past its end, the
    stored list's older games (it reaches further back, with gaps)."""
    seq = list(listed)
    if list_end:
        oldest = listed[-1][1] if listed else "9999"
        seen = {mid for mid, _ in listed}
        seq += sorted(
            (
                (mid, r["meta"]["started_at"])
                for mid, r in stored.items()
                if mid not in seen and r["meta"]["started_at"] < oldest
            ),
            key=lambda row: row[1],
            reverse=True,
        )
    position = {mid: i for i, (mid, _) in enumerate(listed)}

    def season(mid: str) -> str | None:
        if mid in seasons:
            return seasons[mid]
        record = stored.get(mid)
        return (record["meta"].get("season") or {}).get("short") if record else None

    if since is not None:
        ids = [mid for mid, started in seq if started >= since]
        covered = list_end or any(started < since for _, started in seq)
        return Plan(ids, covered, position)
    if period == "act":
        act, ids = None, []
        for mid, _ in seq:
            known = season(mid)
            if act is None:
                act = known
            elif known is not None and known != act:
                return Plan(ids, True, position)
            ids.append(mid)
        exact = all(season(mid) is not None for mid in ids)
        return Plan(ids, list_end, position, exact)
    return Plan([mid for mid, _ in seq], list_end, position)


class ValorantService:
    def __init__(
        self,
        api: HenrikClient,
        repo: PlayerRepository,
        games: GameRepository | None = None,
    ) -> None:
        self.api = api
        self.repo = repo
        self.games = games  # None: use HenrikDev's stored list only
        self._locks: dict[str, asyncio.Lock] = {}
        # Old games HenrikDev wouldn't serve, so the backfill stops asking
        # (until a restart: a few wasted requests then, no table for it)
        self._unservable: set[str] = set()
        # Leaderboard players' stored games not saved in full yet, by match id:
        # (start, region); read from their stored lists at most once a day.
        # Download games: match id -> (start, region), and whose lists are in it
        self._queue: dict[str, tuple[str, str]] = {}
        self._lists_read: datetime | None = None
        self._listed: set[tuple[str, str]] = set()  # (name, tag), lower-case
        self.refreshes = Cooldown(REFRESH_EVERY)  # keyed (screen, name, tag)
        # Each saved game's rounds.pi_players by match id, so Games pied
        # reads a game's JSON once, not on every board
        self._pied: dict[str, tuple[str | None, rounds.PiGame]] = {}  # act, game
        self._pied_lock = asyncio.Lock()
        self._pied_version = 0  # goes up whenever _pied gains games
        # The score-line boards as last counted (_pi_boards), and what they
        # were counted from: counted again only when that changes
        self._counted: tuple[tuple, tuple] | None = None
        self._count_lock = asyncio.Lock()

    async def locate(
        self, name: str, tag: str, region: str | None = None
    ) -> tuple[str, str | None]:
        """(region, puuid) from the account lookup, cached for a day. The
        region given wins; otherwise the account's own, so players outside NA
        don't have to type it. If the lookup is busy, carries on by name in the
        region given; with none given it raises, rather than guess NA."""
        try:
            account = (await self.api.account(name, tag)).get("data") or {}
        except PlayerNotFound:
            raise
        except ValorantError:
            if region is None:
                raise
            return region, None
        found = (account.get("region") or "").lower()
        return region or found or rules.DEFAULT_REGION, account.get("puuid")

    async def find_account(
        self, name: str, tag: str, region: str | None = None
    ) -> tuple[str, str, str, str | None]:
        """A Riot ID's account, for /link: (name and tag as Riot writes them,
        region, puuid), saved to the leaderboard when it has a rank. Raises
        PlayerNotFound when there's no such player."""
        region, puuid = await self.locate(name, tag, region)
        mmr = await self._rank(name, tag, region, puuid)
        shown = rules.account_name(mmr) or (name, tag)
        puuid = puuid or self._puuid(mmr)
        await self._remember(shown[0], shown[1], self._parse_rank(mmr), puuid)
        return shown[0], shown[1], region, puuid

    async def renamed(self, puuid: str) -> tuple[str, str] | None:
        """The account's Riot ID now (for a linked player who renamed), or
        None if the API can't say."""
        try:
            data = (await self.api.account_by_puuid(puuid)).get("data") or {}
        except ValorantError:
            return None
        if data.get("name") and data.get("tag"):
            return data["name"], data["tag"]
        return None

    async def _rank(
        self,
        name: str,
        tag: str,
        region: str,
        puuid: str | None = None,
        fresh: bool = False,
    ) -> dict | None:
        """The v3 mmr payload, or None: stats still work without it."""
        try:
            return await self.api.mmr(name, tag, region, puuid, fresh)
        except ValorantError as e:
            logger.info(f"[VALORANT] {name}#{tag} rank unavailable: {type(e).__name__}")
            return None

    @staticmethod
    def _puuid(mmr: dict | None) -> str | None:
        return (((mmr or {}).get("data") or {}).get("account") or {}).get("puuid")

    async def stats(
        self,
        name: str,
        tag: str,
        region: str | None,
        period: str = rules.DEFAULT_PERIOD,
        now: datetime | None = None,
        background: bool = False,
        fresh: bool = False,
    ) -> StatsReport:
        """The player's Competitive games in the period. Summaries come from
        HenrikDev's stored list where it has them; games missing from it are
        downloaded in background passes (FIRST_NEW_GAMES before the first
        answer). Background passes then download the stored-only games
        in full, for first bloods and placements. Check report.totals_complete
        before showing totals. `fresh` (a Refresh button) asks for the rank
        (and HenrikDev's stored list, when that's all there is) again instead
        of using cached ones; Riot's match list is never cached."""
        now = now or utcnow()
        region, puuid = await self.locate(name, tag, region)
        if self.games is None:
            return await self._stored_stats(
                name, tag, region, period, now, puuid=puuid, fresh=fresh
            )
        mmr = await self._rank(name, tag, region, puuid, fresh)
        puuid = puuid or self._puuid(mmr)
        if puuid is None:
            return await self._stored_stats(
                name, tag, region, period, now, mmr, fresh=fresh
            )
        lock = self._locks.setdefault(puuid, asyncio.Lock())
        async with lock:
            sync = await self._sync(name, tag, region, puuid, period, now, background)
        if not sync.records and sync.source == "saved":
            return await self._stored_stats(
                name, tag, region, period, now, mmr, puuid, fresh
            )
        if sync.expected == 0:
            raise NoMatches(
                f"**{name}#{tag}** has no Competitive matches "
                f"({rules.period_label(period).lower()})."
            )
        recent = sync.records
        season = (
            (recent[0]["meta"].get("season") or {}).get("short")
            if period == "act" and recent
            else None
        )
        current = await self.games.latest_season() if season else None
        details, totals = await asyncio.to_thread(_add_up, recent, puuid)
        latest = sync.latest
        shown = rules.account_name(mmr) or (name, tag)
        rank = self._parse_rank(mmr)
        if not background:
            await self._remember(shown[0], shown[1], rank, puuid)
        return StatsReport(
            name=shown[0],
            tag=shown[1],
            puuid=puuid,
            season=season,
            period=period,
            matches=recent,
            totals=totals,
            details=details,
            latest_details=rules.game_scoreboard(latest) if latest else None,
            latest_detail=rules.game_detail(latest) if latest else None,
            rank=rank,
            source=sync.source,
            expected=sync.expected,
            details_expected=sync.details_expected,
            failed=sync.failed,
            expected_exact=sync.exact,
            region=region,
            current_act=current if current != season else None,
        )

    async def _remember(
        self, name: str, tag: str, rank: rules.Rank | None, puuid: str | None
    ) -> None:
        """Save a looked-up player (for autocomplete and the leaderboard), as
        /valorant mmr does. Needs their rank; never fails the lookup."""
        if self.repo is None or rank is None:
            return
        try:
            await self.repo.save(name, tag, rank.name, rank.rr, puuid)
        except Exception as e:
            logger.warning(f"[VALORANT] couldn't save {name}#{tag}: {e}")

    @staticmethod
    def _parse_rank(mmr: dict | None) -> rules.Rank | None:
        if not mmr:
            return None
        try:
            return rules.parse_rank(mmr)
        except ValueError:
            return None

    # ---------------- Match list ----------------

    async def _read_list(
        self,
        puuid: str,
        region: str,
        state: SyncState | None,
        priority: int,
        chunks: int,
        since: str | None,
        now: datetime,
    ) -> SyncState:
        """New ids from the top of Riot's list, until one we already have."""
        repo = self.games
        known = {mid for mid, _ in await repo.history(puuid)}
        start, read = 0, []
        connected = list_end = False
        for _ in range(chunks):
            payload = await self.api.history(puuid, region, start, priority)
            rows, total = rules.history_entries(payload)
            fresh = [r for r in rows if r[0] not in known]
            await repo.add_history(puuid, fresh)
            read += rows
            if len(fresh) < len(rows):
                connected = True
                break
            start += len(rows)
            if len(rows) < HISTORY_SIZE or (total is not None and start >= total):
                connected = list_end = True
                break
            if since and rows and rows[-1][1] < since:
                break  # the window starts inside what we've read
        if connected and state:
            return SyncState(
                state.complete_from, state.list_end or list_end, state.deep_end
            )
        if read:
            return SyncState(min(r[1] for r in read), list_end, False)
        return SyncState(rules.api_time(now), True, False)

    async def _extend_list(
        self, puuid: str, region: str, state: SyncState, priority: int
    ) -> SyncState:
        """The next HISTORY_SIZE ids below what's listed."""
        repo = self.games
        offset = len(await repo.history(puuid, state.complete_from))
        payload = await self.api.history(puuid, region, offset, priority)
        rows, total = rules.history_entries(payload)
        await repo.add_history(puuid, rows)
        end = len(rows) < HISTORY_SIZE or (
            total is not None and offset + len(rows) >= total
        )
        oldest = min([state.complete_from] + [r[1] for r in rows])
        return SyncState(oldest, end, state.deep_end)

    # ---------------- Games ----------------

    async def _stored_records(
        self,
        name,
        tag,
        region,
        puuid: str | None = None,
        *,
        busy_raises=False,
        keep=True,
    ) -> dict[str, dict]:
        """HenrikDev's stored Competitive summaries by match id ({} if busy,
        or RateLimited with `busy_raises`); `keep=False` doesn't cache the
        list (see api.matches)."""
        try:
            payload = await self.api.matches(name, tag, region, puuid, keep=keep)
        except RateLimited:
            if busy_raises:
                raise
            logger.info(f"[VALORANT] {name}#{tag} stored list: RateLimited")
            return {}
        except ValorantError as e:
            logger.info(f"[VALORANT] {name}#{tag} stored list: {type(e).__name__}")
            return {}
        out = {}
        for m in payload.get("data") or []:
            meta = m.get("meta") or {}
            if meta.get("mode") != "Competitive" or not meta.get("id"):
                continue
            try:
                meta["started_at"] = rules.api_time(
                    rules.parse_time(meta["started_at"])
                )
            except (KeyError, TypeError, ValueError):
                continue
            out[meta["id"]] = m
        return out

    async def _download(
        self,
        name: str,
        tag: str,
        region: str,
        plan: Plan,
        wanted: list[str],
        priority: int,
        budget: int,
        state: dict,
        puuid: str | None = None,
    ) -> int:
        """Download up to `budget` of the wanted games, newest first: the whole
        page when PAGE_WHEN_MISSING+ of its 10 are wanted, else one by one."""
        first = wanted[0]
        start = plan.position.get(first)
        if start is not None and state["pages"]:
            block = start - start % LIVE_PAGE_SIZE
            in_block = [
                mid for mid in wanted
                if block <= plan.position.get(mid, -1) < block + LIVE_PAGE_SIZE
            ]  # fmt: skip
            if len(in_block) >= PAGE_WHEN_MISSING:
                page = await self.api.live_matches(
                    name, tag, region, block, priority=priority,
                    cost=1 + len(in_block), puuid=puuid,
                )  # fmt: skip
                games = [g for g in (rules.compact_game(m) for m in page) if g]
                await self.games.save_games(games)
                got = {g["id"] for g in games} & set(in_block)
                if not got:
                    state["pages"] = False  # didn't line up: go one by one
                return len(got)
        count = 0
        for mid in wanted[:budget]:
            try:
                raw = await self.api.game(mid, region, priority)
            except (PlayerNotFound, ApiUnavailable) as e:
                # HenrikDev can't serve this one game (404 or an error): skip it.
                logger.info(f"[VALORANT] game {mid}: {type(e).__name__}")
                raw = {}
            game = rules.compact_game(raw)
            if game is None or game["id"] != mid:
                state["failed"].add(mid)
                continue
            await self.games.save_games([game])
            count += 1
        return count

    async def _sync(
        self,
        name: str,
        tag: str,
        region: str,
        puuid: str,
        period: str,
        now: datetime,
        background: bool,
    ) -> Sync:
        repo = self.games
        budget = PASS_NEW_GAMES if background else FIRST_NEW_GAMES
        hours = rules.period_hours(period)
        since = rules.api_time(now - timedelta(hours=hours)) if hours else None
        state = await repo.sync_state(puuid)
        source = "live"
        try:
            state = await self._read_list(
                puuid, region, state, NOW, LIST_CHUNKS, since, now
            )
        except (RateLimited, ApiUnavailable) as e:
            logger.info(f"[VALORANT] {name}#{tag} match list: {type(e).__name__}")
            source = "saved"
        stored = await self._stored_records(name, tag, region, puuid)
        work = {"pages": True, "failed": set()}
        downloaded = list_reads = 0
        while True:
            listed = await repo.history(puuid, state.complete_from) if state else []
            list_end = state.list_end if state else True
            listed_ids = {mid for mid, _ in listed}
            stored_ids = [m for m in stored if m not in listed_ids]
            seasons = await repo.seasons([mid for mid, _ in listed] + stored_ids)
            plan = _plan(listed, list_end, stored, seasons, period, since)
            if source != "live":
                break
            try:
                if not plan.covered and state and not state.list_end:
                    if list_reads >= MAX_LIST_READS:
                        break
                    state = await self._extend_list(puuid, region, state, NOW)
                    list_reads += 1
                    continue
                # 1. Games with no summary anywhere: needed for the totals.
                missing = [
                    mid for mid in plan.ids
                    if mid not in seasons and mid not in stored
                    and mid not in work["failed"]
                ]  # fmt: skip
                if missing:
                    if downloaded >= budget:
                        break
                    downloaded += await self._download(
                        name, tag, region, plan, missing, NOW,
                        budget - downloaded, work, puuid,
                    )  # fmt: skip
                    continue
                # 2. Stored-only games in full (background): first bloods, and
                # saved so later lookups never fetch them again.
                detail = [
                    mid for mid in plan.ids
                    if mid not in seasons and mid not in work["failed"]
                ]  # fmt: skip
                if detail and background and downloaded < budget:
                    downloaded += await self._download(
                        name, tag, region, plan, detail, LATER,
                        budget - downloaded, work, puuid,
                    )  # fmt: skip
                    continue
            except (RateLimited, ApiUnavailable) as e:
                logger.info(f"[VALORANT] {name}#{tag} games: {type(e).__name__}")
            break
        if state is None and source != "live":
            # Never listed and the API is busy: the caller falls back to the
            # stored list, labelled as such.
            return Sync([], None, None, 0, 0, source)
        if state is not None and source == "live":
            await repo.set_sync(puuid, state)
        records, newest, detailed = await self._records(plan.ids, puuid, stored)
        expected = len(plan.ids) if plan.covered else None
        if source != "live":  # the API is busy: show what's saved, labelled
            expected = len(records)
        logger.info(
            f"[VALORANT] {name}#{tag} {period}: {downloaded} downloaded, "
            f"{len(records)}/{expected if expected is not None else '?'} games, "
            f"{detailed} with detail" + (" (background)" if background else "")
        )
        return Sync(
            records,
            newest,
            expected,
            len(plan.ids),
            len(work["failed"] & set(plan.ids)),
            source,
            plan.exact or source != "live",
        )

    async def _records(
        self, ids: list[str], puuid: str, stored: dict[str, dict]
    ) -> tuple[list[dict], dict | None, int]:
        """The player's record of each game (rules.record_for from the saved
        game, else HenrikDev's stored summary), the newest saved game (for
        the scoreboard) and how many were saved. Read READ_CHUNK games at a
        time, each dropped once its record is made, off the event loop: a
        whole history (1,000+ games) at once took ~150 MB and froze the bot."""
        records: list[dict] = []
        newest, detailed = None, 0
        for start in range(0, len(ids), READ_CHUNK):
            chunk = ids[start : start + READ_CHUNK]
            raw = await self.games.raw_games(chunk)
            part, first = await asyncio.to_thread(
                _read_records, chunk, raw, puuid, stored, keep_first=start == 0
            )
            records += part
            newest = newest or first
            detailed += len(raw)
        return records, newest, detailed

    async def _stored_stats(
        self,
        name: str,
        tag: str,
        region: str,
        period: str,
        now: datetime,
        mmr: dict | None = None,
        puuid: str | None = None,
        fresh: bool = False,
    ) -> StatsReport:
        """HenrikDev's stored list (it misses matches nobody fetched live), plus
        details for the newest DETAILED_MATCHES. `fresh`: skip the cached list."""
        if mmr is None:
            payload, mmr = await asyncio.gather(
                self.api.matches(name, tag, region, puuid, fresh),
                self._rank(name, tag, region, puuid, fresh),
            )
        else:
            payload = await self.api.matches(name, tag, region, puuid, fresh)
        matches = payload.get("data") or []
        if not matches:
            raise NoMatches(f"No matches found for **{name}#{tag}**.")
        puuid = (matches[0].get("stats") or {}).get("puuid")
        recent, season = rules.select_period(matches, period, now)
        if not recent:
            raise NoMatches(
                f"**{name}#{tag}** has no Competitive matches "
                f"({rules.period_label(period).lower()})."
            )
        ids = [(m.get("meta") or {}).get("id") for m in recent[:DETAILED_MATCHES]]
        skipped = False
        try:
            raw = await self.api.matches_by_id(ids)
        except RateLimited:
            # The totals don't need these; show them without first bloods.
            raw, skipped = {}, True
        details = {mid: rules.match_detail(d) for mid, d in raw.items() if d}
        shown = rules.account_name(mmr) or (name, tag)
        await self._remember(
            shown[0], shown[1], self._parse_rank(mmr), puuid or self._puuid(mmr)
        )
        return StatsReport(
            name=shown[0],
            tag=shown[1],
            puuid=puuid,
            season=season,
            period=period,
            matches=recent,
            totals=await asyncio.to_thread(rules.totals, recent, details, puuid),
            details=details,
            latest_details=raw.get(ids[0]) if ids else None,
            rank=self._parse_rank(mmr),
            details_skipped=skipped,
            source="stored",
            expected=len(recent),
            details_expected=len(details),
            region=region,
        )

    async def saved_game(self, match_id: str) -> dict | None:
        """One saved game (every player's numbers), or None if it isn't saved."""
        if self.games is None:
            return None
        return (await self.games.games([match_id])).get(match_id)

    async def refetch_old_games(
        self, batch: int = REFETCH_BATCH, region: str = rules.DEFAULT_REGION
    ) -> RefetchResult:
        """Download saved games from before the current version (round data,
        then the round log), newest first, in the background (people's commands go first). Ones
        HenrikDev doesn't have (404) are kept as they were and not asked for
        again; when it's busy or down, the rest wait for the next run."""
        result = RefetchResult()
        if self.games is None:
            return result
        ids = await self.games.outdated(batch + 1)
        result.left = len(ids) > batch
        failed = []
        for mid in ids[:batch]:
            try:
                raw = await self.api.game(mid, region, LATER)
            except (RateLimited, ApiUnavailable) as e:
                result.rate_limited = isinstance(e, RateLimited)
                result.left = True
                logger.info(f"[VALORANT] refetch paused: {type(e).__name__}")
                break
            except PlayerNotFound:
                raw = {}  # HenrikDev doesn't have this game
            game = rules.compact_game(raw)
            # Still no round data: asking again won't help.
            if game is None or game["id"] != mid or not rounds.is_current(game):
                failed.append(mid)
                continue
            await self.games.save_games([game])
            self._pied.pop(mid, None)  # read again for Games pied, with its new log
            result.saved += 1
        await self.games.mark_refetch_failed(failed)
        result.failed = len(failed)
        result.waiting, result.total = await self.games.refetch_counts()
        return result

    async def save_leaderboard_games(
        self, now: datetime | None = None, budget: int = SAVE_GAMES
    ) -> SaveRun:
        """Download up to `budget` of leaderboard players' unsaved games,
        newest first across everyone, skipping ones HenrikDev won't serve. The
        queue comes from each player's lists, read every LISTS_EVERY (a player
        new to the leaderboard on the next run): HenrikDev's stored list and
        the top of Riot's match list. A run stopped by a 429 while reading
        lists goes on from the lists left. All in the background (people's
        commands go first)."""
        result = SaveRun()
        if self.games is None:
            return result
        now = now or utcnow()
        if self._lists_read is None or now - self._lists_read >= LISTS_EVERY:
            self._queue, self._listed, self._lists_read = {}, set(), now
        for p in await self.repo.all():
            who = (p["name"].lower(), p["tag"].lower())
            if who in self._listed:
                continue  # read since the last full read
            try:
                await self._read_lists(p["name"], p["tag"], now)
            except RateLimited:
                result.rate_limited = True  # the lists left wait a run
                return result
            except ValorantError as e:
                logger.info(f"[VALORANT] lists skipped {p['name']}#{p['tag']}: {e}")
            self._listed.add(who)
            result.lists += 1
        todo = await self._unsaved_newest_first(self._queue)
        todo = [g for g in todo if g[1] not in self._unservable]
        result.saved, result.left, result.rate_limited = await self._save_games(
            todo, budget, unservable=True
        )
        return result

    async def queued(self) -> int:
        """Games in the Download games queue not saved yet (no API calls): the
        count to show at startup, before the first run."""
        todo = await self._unsaved_newest_first(self._queue)
        return sum(g[1] not in self._unservable for g in todo)

    async def _read_lists(self, name: str, tag: str, now: datetime) -> None:
        """Add a player's games to the queue: their HenrikDev stored list,
        then the top of Riot's match list (saved as their history, which a
        lookup reads too)."""
        stored, region = await self._stored_list(name, tag)
        for mid, m in stored.items():
            self._queue.setdefault(mid, (m["meta"]["started_at"], region))
        region, puuid = await self.locate(name, tag)
        if puuid is None:
            return
        async with self._locks.setdefault(puuid, asyncio.Lock()):
            state = await self._read_list(
                puuid, region, await self.games.sync_state(puuid), LATER, 1, None, now
            )
            await self.games.set_sync(puuid, state)
        for mid, started in await self.games.history(puuid):
            self._queue.setdefault(mid, (started, region))

    def lists_data(self) -> dict:
        """The queue and what's been read for it, to keep over a restart, so
        the first run after one doesn't read every list again (JSON)."""
        return {
            "read": self._lists_read.isoformat() if self._lists_read else None,
            "listed": sorted(list(who) for who in self._listed),
            "queue": self._queue,
            "unservable": sorted(self._unservable),
        }

    def load_lists(self, data) -> int:
        """Take back what `lists_data` kept (nothing if it's broken); returns
        how many games are queued."""
        try:
            read = datetime.fromisoformat(data["read"]) if data["read"] else None
            listed = {(name, tag) for name, tag in data["listed"]}
            queue = {
                mid: (started, region)
                for mid, (started, region) in data["queue"].items()
            }
            unservable = set(data["unservable"])
        except (KeyError, TypeError, ValueError):
            return 0
        self._lists_read, self._listed, self._queue = read, listed, queue
        self._unservable |= unservable
        return len(queue)

    async def _stored_list(
        self, name: str, tag: str, tries: int = STORED_LIST_TRIES
    ) -> tuple[dict[str, dict], str]:
        """One player's stored summaries and region, for the background
        backfill: on a 429 it waits as long as HenrikDev asks and tries again
        (people's commands don't wait on it), then gives up with RateLimited."""
        for attempt in range(tries):
            try:
                region, puuid = await self.locate(name, tag)
                # Not cached: the job reads it again in 6 hours, and 47
                # players' lists would sit in memory until then
                stored = await self._stored_records(
                    name, tag, region, puuid, busy_raises=True, keep=False
                )
                return stored, region
            except RateLimited as e:
                logger.info(
                    f"[VALORANT] {name}#{tag} stored list busy, waiting "
                    f"{e.retry_after:.0f}s (try {attempt + 1} of {tries})"
                )
                if attempt + 1 == tries:
                    raise
                await asyncio.sleep(e.retry_after)
        raise RateLimited(0)  # tries == 0

    async def _unsaved_newest_first(
        self, games: dict[str, tuple[str, str]]
    ) -> list[tuple[str, str, str]]:
        saved = await self.games.seasons(list(games))
        return sorted(
            ((started, mid, region) for mid, (started, region) in games.items()
             if mid not in saved),
            reverse=True,
        )  # fmt: skip

    async def _save_games(
        self, todo: list[tuple[str, str, str]], budget: int, unservable=False
    ) -> tuple[int, int, bool]:
        """Download and save up to `budget` of these games: (saved, left, the
        API asked for a break). `unservable`: remember the ones HenrikDev
        doesn't have, so they aren't asked for again."""
        saved = 0
        for i, (_started, mid, region) in enumerate(todo[:budget]):
            try:
                raw = await self.api.game(mid, region, LATER)
            except RateLimited:
                return saved, len(todo) - i, True
            except (PlayerNotFound, ApiUnavailable) as e:
                logger.info(f"[VALORANT] game {mid}: {type(e).__name__}")
                if unservable and isinstance(e, PlayerNotFound):
                    self._unservable.add(mid)
                continue
            if (game := rules.compact_game(raw)) and game["id"] == mid:
                await self.games.save_games([game])
                saved += 1
            elif unservable:
                self._unservable.add(mid)
        return saved, max(0, len(todo) - budget), False

    async def mmr(
        self,
        name: str,
        tag: str,
        region: str | None,
        period: str = rules.DEFAULT_MMR_PERIOD,
        now: datetime | None = None,
        fresh: bool = False,
    ) -> MMRReport:
        """Looks the player up and saves them for the leaderboard; `fresh`
        (a Refresh button) asks for the rank and RR history again instead of
        using cached answers."""
        now = now or utcnow()
        region, puuid = await self.locate(name, tag, region)
        current, recent, stored = await asyncio.gather(
            self.api.mmr(name, tag, region, puuid, fresh),
            self.api.mmr_history(name, tag, region, puuid, fresh),
            self.api.stored_mmr(name, tag, region, puuid, fresh),
        )
        rank = rules.parse_rank(current)
        puuid = puuid or self._puuid(current)
        shown = rules.account_name(current) or (name, tag)  # Riot's spelling
        await self.repo.save(*shown, rank.name, rank.rr, puuid)
        history = await self._placement_results(
            rules.mark_placements(rules.merge_history(recent, stored)), puuid
        )
        hours = rules.period_hours(period) or 24
        summary = rules.summarize_mmr(history, now - timedelta(hours=hours))
        shown = rules.account_name(current) or (name, tag)
        return MMRReport(shown[0], shown[1], period, rank, summary, history)

    async def _placement_results(
        self, history: list[dict], puuid: str | None
    ) -> list[dict]:
        """Placement games have no RR change to read a result from: take it
        from the saved game when there is one (copies, not the cached rows)."""
        ids = [r["match_id"] for r in history if rules.is_placement(r)]
        if not ids or self.games is None or puuid is None:
            return history
        saved = await self.games.games(ids)
        out = []
        for row in history:
            game = saved.get(row["match_id"]) if rules.is_placement(row) else None
            record = rules.record_for(game, puuid) if game else None
            if record is not None:
                row = {**row, "result": rules.outcome(record).result}
            out.append(row)
        return out

    async def leaderboard(self) -> list[dict]:
        return rules.sort_leaderboard(await self.repo.all())

    async def pi_board(self) -> PiBoard:
        """Leaderboard players who've been pied, most games pied first, from
        every saved game and from this act's, with how many of their games are
        read out of the ones the bot knows of (no API calls). The counting is
        kept until games are read or the players change (read_pied counts it
        again in the background after a job), so a click only adds the
        players' current ranks and names."""
        players = await self.repo.all()
        games = await self._pi_games()
        act = await self.games.latest_season() if self.games else None
        tracked = frozenset(_board_key(p) for p in players)
        key = (self._pied_version, tracked, act)
        async with self._count_lock:  # two clicks at once count once
            if self._counted is None or self._counted[0] != key:
                # Off the event loop: every saved game's marks (~0.4 s for
                # 11,000 games on the server, more as games are saved)
                result = await asyncio.to_thread(_pi_boards, players, games, act)
                self._counted = (key, result)
            board, counted, act_board, act_counted, others = self._counted[1]
        now = {_board_key(p): p for p in players}  # current ranks and names
        board, act_board = _fresh(board, now), _fresh(act_board, now)
        others = {m: (_fresh(a, now), _fresh(b, now)) for m, (a, b) in others.items()}
        puuids = sorted(counted.puuids)
        unread = await self.games.unsaved(puuids) if self.games else 0
        return PiBoard(
            board, counted.games, counted.games + unread,
            act, act_board, act_counted.games, counted.first, others,
        )  # fmt: skip

    async def _pi_games(self) -> list[tuple[str | None, rounds.PiGame]]:
        """Every saved game's act, start and pi_players, reading only games not read before
        (all of them the first time, off the event loop: a few seconds)."""
        if self.games is None:
            return []
        async with self._pied_lock:  # two boards at once read them once
            ids = await self.games.logged_ids()
            new = sorted(ids - self._pied.keys())
            for start in range(0, len(new), READ_CHUNK):  # a few MB at a time
                rows = await self.games.logged_games(new[start : start + READ_CHUNK])
                self._pied.update(await asyncio.to_thread(_read_pi, rows))
                self._pied_version += 1
            return [self._pied[i] for i in ids if i in self._pied]

    async def read_pied(self) -> None:
        """Read for Games pied the saved games not read yet and count the
        boards again if anything changed: the jobs call it after saving games
        or changing players, so a Games pied click has nothing left to do."""
        await self.pi_board()

    def pied_data(self) -> dict:
        """The games read for Games pied, to keep over a restart (JSON)."""
        return {
            "score": list(rounds.PI_SCORE),
            "format": PIED_FORMAT,
            "games": {
                mid: [act, started, [list(p) for p in players]]
                for mid, (act, (started, players)) in self._pied.items()
            },
        }

    def load_pied(self, data) -> int:
        """Take back what `pied_data` kept (nothing if it was counted for
        another pi score or kept in an older shape, or is broken); returns how
        many games."""
        try:
            if (
                data["score"] != list(rounds.PI_SCORE)
                or data.get("format") != PIED_FORMAT
            ):
                return 0
            games = {
                mid: (act, (started, tuple(tuple(p) for p in players)))
                for mid, (act, started, players) in data["games"].items()
            }
        except (KeyError, TypeError, ValueError):
            return 0
        self._pied.update(games)
        self._pied_version += 1
        return len(games)

    async def remove(self, players: list[tuple[str, str]]) -> list[tuple[str, str]]:
        removed = await self.repo.delete_many(players)
        for name, tag in players:
            self.api.forget(name, tag)
        return removed

    async def _current_rank(
        self, name: str, tag: str, puuid: str | None = None
    ) -> dict:
        """v3 mmr, asked in NA first: most players are there, so one call.
        When NA doesn't know them or has no rank for them, the account lookup
        finds their own region (one more call, cached for a day); only its
        "not found" means the player is gone. With the puuid saved both go by
        the account, so a player who renamed is still found (the answer has
        their new Riot ID)."""
        try:
            answer = await self.api.mmr(name, tag, rules.DEFAULT_REGION, puuid)
            rules.parse_rank(answer)
            return answer
        except (PlayerNotFound, ValueError):
            pass
        if puuid:
            account = (await self.api.account_by_puuid(puuid)).get("data") or {}
            region = (account.get("region") or "").lower() or rules.DEFAULT_REGION
        else:
            region, puuid = await self.locate(name, tag)
        return await self.api.mmr(name, tag, region, puuid)

    async def refresh_one(
        self, name: str, tag: str, now: datetime | None = None
    ) -> tuple[str, str, bool]:
        """A leaderboard lookup's player: their rank again if the saved one is
        older than LOOKUP_FRESH, saved under Riot's spelling. Returns the Riot
        ID to find them by now (a renamed player's new one) and whether what's
        saved changed; the ID asked for, unchanged, if they aren't saved. Any API trouble keeps the saved rank (a lookup
        never removes a player: the 6-hour refresh does that), and their lists
        are read again on the next Download games run, so their new games
        come first."""
        now = now or utcnow()
        key = (name.lower(), tag.lower())
        player = next(
            (p for p in await self.repo.all()
             if (p["name"].lower(), p["tag"].lower()) == key),
            None,
        )  # fmt: skip
        if player is None:
            return name, tag, False
        self._listed.discard(key)  # read their lists again next run
        moment = rules.saved_at(player["last_updated"])
        if moment is not None and now - moment < LOOKUP_FRESH:
            return name, tag, False
        try:
            answer = await self._current_rank(
                player["name"], player["tag"], player["puuid"]
            )
            rank = rules.parse_rank(answer)
        except (ValorantError, ValueError) as e:
            logger.info(f"[VALORANT] lookup kept {name}#{tag}: {type(e).__name__}")
            return name, tag, False
        shown = rules.account_name(answer) or (player["name"], player["tag"])
        puuid = self._puuid(answer) or player["puuid"]
        await self.repo.save(*shown, rank.name, rank.rr, puuid)
        return shown[0], shown[1], True

    async def refresh(
        self, now: datetime | None = None, pause: float = 0
    ) -> RefreshResult:
        """Update stale ranks, and any player saved before their puuid was. A
        player is removed only when the API says they don't exist; other errors
        leave them for the next run. A renamed player is saved under their new
        Riot ID."""
        now = now or utcnow()
        players = await self.repo.all()
        due = [
            p for p in players
            if not p["puuid"]
            or rules.is_stale(p["last_updated"], now, REFRESH_AFTER_HOURS)
        ]  # fmt: skip
        result = RefreshResult(skipped=len(players) - len(due))
        for start in range(0, len(due), REFRESH_BATCH):
            batch = due[start : start + REFRESH_BATCH]
            answers = await asyncio.gather(
                *(self._current_rank(p["name"], p["tag"], p["puuid"]) for p in batch),
                return_exceptions=True,
            )
            updates, gone = [], []
            for player, answer in zip(batch, answers, strict=True):
                who = f"{player['name']}#{player['tag']}"
                if isinstance(answer, RateLimited):
                    result.rate_limited = True
                elif isinstance(answer, PlayerNotFound):
                    gone.append((player["name"], player["tag"]))
                elif isinstance(answer, Exception):
                    logger.warning(f"Kept {who}: {type(answer).__name__}: {answer}")
                    result.kept += 1
                else:
                    try:
                        rank = rules.parse_rank(answer)
                    except ValueError as e:
                        logger.warning(f"Kept {who}: {e}")
                        result.kept += 1
                        continue
                    name, tag = rules.account_name(answer) or (
                        player["name"],
                        player["tag"],
                    )
                    puuid = self._puuid(answer) or player["puuid"]
                    updates.append((name, tag, rank.name, rank.rr, puuid))
            await self.repo.save_many(updates)
            if gone:
                logger.info(f"Removing players the API doesn't know: {gone}")
                await self.repo.delete_many(gone)
            result.updated += len(updates)
            result.removed += len(gone)
            if result.rate_limited:
                logger.warning("Valorant refresh stopped: rate limited")
                break
            if pause and start + REFRESH_BATCH < len(due):
                await asyncio.sleep(pause)
        logger.info(f"Valorant refresh: {result}")
        return result


# kept Games pied games: 2 added "ended on it" to each player, 3 the 4/20
# and 0-kill marks, 4 goose eggs need 10 deaths, 5 first bloods, first deaths
# and rounds (the Openers boards), 6 match MVP, bottom frag and last in the
# lobby (the MVP boards), 7 head, body and leg shots (the shot boards)
PIED_FORMAT = 7
MIN_SHARE_GAMES = 20  # games before a player ranks on a share board


READ_CHUNK = 100  # saved games read at a time (each is ~20 KB of JSON)


def _read_records(
    ids: list[str],
    raw: dict[str, tuple[str, str | None]],
    puuid: str,
    stored: dict[str, dict],
    keep_first: bool,
) -> tuple[list[dict], dict | None]:
    """_records' work for one chunk (in a thread): each game's record, and
    the first game itself when `keep_first`."""
    records, first = [], None
    for i, mid in enumerate(ids):
        if mid in raw:
            game_text, log_text = raw[mid]
            game = json.loads(game_text)
            log = json.loads(log_text) if log_text else None
            record = rules.record_for(game, puuid, log)
            if keep_first and i == 0:
                first = game
        else:
            record = stored.get(mid)
        if record:
            records.append(record)
    return records, first


def _add_up(records: list[dict], puuid: str) -> tuple[dict, rules.Totals]:
    """stats' totals (in a thread): each saved game's details, then every
    number on the screen. 1,300 games took ~200 ms, too long on the loop."""
    details = {r["meta"]["id"]: d for r in records if (d := rules.record_detail(r))}
    return details, rules.totals(records, details, puuid)


def _board_key(player: dict) -> tuple[str, str]:
    return (player["name"].lower(), player["tag"].lower())


COUNTED = ("count", "exact", "place", "rounds", "games", "shots", "rate")  # numbers


def _fresh(rows: list[dict], players: dict[tuple[str, str], dict]) -> list[dict]:
    """Kept board rows with each player's current saved row (rank, Riot's
    spelling) under their counts and place."""
    return [
        {**players.get(_board_key(r), r), **{k: r[k] for k in COUNTED if k in r}}
        for r in rows
    ]


def _pi_boards(players: list[dict], games: list, act: str | None) -> tuple:
    """pi_board's counting (in a thread): every score line's rows, all time
    and this act, and the π counts for each."""
    every = [g for _, g in games]
    this_act = [g for season, g in games if act and season == act]
    board, counted = _pi_board(players, every)
    act_board, act_counted = _pi_board(players, this_act)
    others = {
        mark: (
            _pi_board(players, every, mark)[0],
            _pi_board(players, this_act, mark)[0],
        )
        for mark in rounds.MARKS
        if mark != "pi"
    }
    every_shares = rounds.share_counts(every, {_board_key(p) for p in players})
    act_shares = rounds.share_counts(this_act, {_board_key(p) for p in players})
    for mark in rounds.SHARE_BOARDS:
        others[mark] = (
            _share_board(players, every_shares, mark),
            _share_board(players, act_shares, mark),
        )
    return board, counted, act_board, act_counted, others


def _share_board(
    players: list[dict], shares: dict[tuple[str, str], rounds.Shares], mark: str
) -> list[dict]:
    """A board ranked by share (rounds.SHARE_BOARDS: first bloods of rounds,
    match MVPs of games, headshots of shots...), highest first or, for a
    lowest board, lowest first, for players with MIN_SHARE_GAMES games: a
    count would only show who plays the most."""
    tracked = {_board_key(p): p for p in players}
    counted, per, lowest = rounds.SHARE_BOARDS[mark]
    board = []
    for key, o in shares.items():
        out_of = getattr(o, per)
        if o.games >= MIN_SHARE_GAMES and out_of:
            count = getattr(o, counted)
            board.append({**tracked[key], "count": count, "exact": 0,
                          per: out_of, "rate": count / out_of})  # fmt: skip
    first = 1 if lowest else -1
    board.sort(key=lambda p: (first * p["rate"], -p["count"], p["name"].lower()))
    # Places as shown (to 0.1%): equal shares share a place
    return placed(board, lambda p: round(1000 * p["rate"]))


def _read_pi(rows: list[tuple[str, str | None, str, str, str]]) -> dict:
    return {
        match_id: (act, (started, rounds.pi_players(json.loads(game), json.loads(log))))
        for match_id, act, started, game, log in rows
    }


def _pi_board(
    players: list[dict], games: list[rounds.PiGame], mark: str = "pi"
) -> tuple[list[dict], rounds.PiCounts]:
    """Leaderboard players with a score line (`mark`), most games first."""
    tracked = {(p["name"].lower(), p["tag"].lower()): p for p in players}
    counted = rounds.pi_counts(games, set(tracked), mark)
    board = [
        {**tracked[key], "count": n, "exact": counted.exact.get(key, 0)}
        for key, n in counted.pied.items()
        if n
    ]
    board.sort(key=lambda p: (-p["count"], -p["exact"], p["name"].lower()))
    return placed(board, lambda p: p["count"]), counted
