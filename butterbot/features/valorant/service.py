"""Valorant lookups, the leaderboard and the background rank refresh."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta

from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.features.valorant import rules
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
FIRST_NEW_GAMES = 10
PASS_NEW_GAMES = 10  # one page: the message updates about every 30-40 s
# In a block of 10, download the whole page (1 + up to 10 requests) when at least
# this many are missing; otherwise fetch the missing games one by one (2 each).
PAGE_WHEN_MISSING = 6
LIST_CHUNKS_FIRST = 1  # Riot list requests (20 ids each) before the first answer
LIST_CHUNKS_PASS = 5
REFRESH_AFTER_HOURS = 2
REFRESH_BATCH = 5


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
    complete_from: datetime | None = None  # set when older matches aren't loaded yet
    latest_detail: rules.MatchDetail | None = None  # first bloods for latest_details
    source: str = "live"  # live, saved (API busy, saved matches) or stored

    def first_bloods(self) -> tuple[int, int, int]:
        """(first bloods, first deaths, matches analysed)."""
        fb = sum(d.first_bloods.get(self.puuid, 0) for d in self.details.values())
        fd = sum(d.first_deaths.get(self.puuid, 0) for d in self.details.values())
        return fb, fd, len(self.details)

    def placements(self) -> list[int]:
        out = []
        for m in self.matches:
            detail = self.details.get((m.get("meta") or {}).get("id"))
            place = detail.placement(self.puuid) if detail and self.puuid else None
            if place:
                out.append(place)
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
class Sync:
    records: list[dict]  # the player's games in the period, newest first
    latest: dict | None  # the newest saved game in the period, for the scoreboard
    complete: bool  # the whole period is loaded
    source: str  # live, or saved (the API couldn't be reached)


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

    async def _rank(self, name: str, tag: str, region: str) -> dict | None:
        """The v3 mmr payload, or None: stats still work without it."""
        try:
            return await self.api.mmr(name, tag, region)
        except ValorantError as e:
            logger.info(f"[VALORANT] {name}#{tag} rank unavailable: {type(e).__name__}")
            return None

    async def _puuid(self, name: str, tag: str, mmr: dict | None) -> str | None:
        puuid = (((mmr or {}).get("data") or {}).get("account") or {}).get("puuid")
        if puuid:
            return puuid
        try:
            account = await self.api.account(name, tag)
        except PlayerNotFound:
            raise
        except ValorantError:
            return None
        return (account.get("data") or {}).get("puuid")

    async def stats(
        self,
        name: str,
        tag: str,
        region: str,
        period: str = rules.DEFAULT_PERIOD,
        now: datetime | None = None,
        background: bool = False,
    ) -> StatsReport:
        """The player's Competitive games in the period. The first answer
        downloads at most FIRST_NEW_GAMES new games; background=True passes
        (lower priority, waiting for the API limit instead of failing) load the
        rest. Games are saved once for everyone in them."""
        now = now or utcnow()
        if self.games is None:
            return await self._stored_stats(name, tag, region, period, now)
        mmr = await self._rank(name, tag, region)
        puuid = await self._puuid(name, tag, mmr)
        if puuid is None:
            return await self._stored_stats(name, tag, region, period, now, mmr)
        lock = self._locks.setdefault(puuid, asyncio.Lock())
        async with lock:
            sync = await self._sync(name, tag, region, puuid, period, now, background)
        if not sync.records and sync.source == "saved":
            return await self._stored_stats(name, tag, region, period, now, mmr)
        if not sync.records:
            if not sync.complete:
                raise NoMatches(
                    f"Couldn't load **{name}#{tag}**'s matches yet. "
                    "Try again in a minute."
                )
            raise NoMatches(
                f"**{name}#{tag}** has no Competitive matches "
                f"({rules.period_label(period).lower()})."
            )
        recent = sync.records
        season = (
            (recent[0]["meta"].get("season") or {}).get("short")
            if period == "act"
            else None
        )
        details = {r["meta"]["id"]: d for r in recent if (d := rules.record_detail(r))}
        latest = sync.latest
        shown = rules.account_name(mmr) or (name, tag)
        return StatsReport(
            name=shown[0],
            tag=shown[1],
            puuid=puuid,
            season=season,
            period=period,
            matches=recent,
            totals=rules.totals(recent),
            details=details,
            latest_details=rules.game_scoreboard(latest) if latest else None,
            latest_detail=rules.game_detail(latest) if latest else None,
            rank=self._parse_rank(mmr),
            complete_from=None
            if sync.complete
            else rules.parse_time(recent[-1]["meta"]["started_at"]),
            source=sync.source,
        )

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

    async def _download_page(
        self, name, tag, region, puuid, start: int, missing: int, priority: int
    ) -> list[dict]:
        page = await self.api.live_matches(
            name, tag, region, start, priority=priority, cost=1 + missing
        )
        games = [g for g in (rules.compact_game(m) for m in page) if g]
        await self.games.save_games(games)
        return games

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
        priority = LATER if background else NOW
        budget = PASS_NEW_GAMES if background else FIRST_NEW_GAMES
        hours = rules.period_hours(period)
        since = rules.api_time(now - timedelta(hours=hours)) if hours else None
        state = await repo.sync_state(puuid)
        source = "live"
        try:
            state = await self._read_list(
                puuid,
                region,
                state,
                priority,
                LIST_CHUNKS_PASS if background else LIST_CHUNKS_FIRST,
                since,
                now,
            )
        except (RateLimited, ApiUnavailable) as e:
            logger.info(f"[VALORANT] {name}#{tag} match list: {type(e).__name__}")
            source = "saved"
        downloaded, failed = 0, set()
        use_pages = True  # off if a page doesn't line up with the list
        complete = False
        while state is not None:
            rows = await repo.history(puuid, state.complete_from)
            if since:
                inside = [r for r in rows if r[1] >= since]
            else:
                inside = rows
            seasons = await repo.seasons([mid for mid, _ in inside])
            act = seasons.get(inside[0][0]) if (period == "act" and inside) else None
            boundary = False
            if period == "act" and act:
                for i, (mid, _) in enumerate(inside):
                    if mid in seasons and seasons[mid] != act:
                        inside, boundary = inside[:i], True
                        break
            missing = [
                i for i, (mid, _) in enumerate(inside)
                if mid not in seasons and mid not in failed
            ]  # fmt: skip
            if source == "saved":
                complete = False
                break
            if missing:
                if downloaded >= budget:
                    break
                first = missing[0] - missing[0] % LIVE_PAGE_SIZE
                block = [
                    mid for mid, _ in rows[first : first + LIVE_PAGE_SIZE]
                    if mid not in seasons and mid not in failed
                ]  # fmt: skip
                try:
                    if use_pages and len(block) >= PAGE_WHEN_MISSING:
                        got = await self._download_page(
                            name, tag, region, puuid, first, len(block), priority
                        )
                        new = {g["id"] for g in got} & set(block)
                        downloaded += len(new)
                        if not new:
                            use_pages = False  # fetch these one by one instead
                    else:
                        for mid in block[: max(1, budget - downloaded)]:
                            game = rules.compact_game(
                                await self.api.game(mid, region, priority)
                            )
                            if game is None or game["id"] != mid:
                                failed.add(mid)
                                continue
                            await repo.save_games([game])
                            downloaded += 1
                except (RateLimited, ApiUnavailable) as e:
                    logger.info(f"[VALORANT] {name}#{tag} games: {type(e).__name__}")
                    break
                continue
            # Everything listed in the period is saved. Does the list reach back
            # far enough?
            if boundary or (since and rows and rows[-1][1] < since):
                complete = True
                break
            try:
                if not state.list_end:
                    state = await self._extend_list(puuid, region, state, priority)
                    continue
                if not state.deep_end and period != "day":
                    # Past the end of Riot's list: HenrikDev's own pages go deeper.
                    if downloaded >= budget:
                        break
                    got = await self._download_page(
                        name, tag, region, puuid, len(rows), LIVE_PAGE_SIZE, priority
                    )
                    mine = [g for g in got if rules.record_for(g, puuid)]
                    await repo.add_history(
                        puuid, [(g["id"], g["started_at"]) for g in mine]
                    )
                    downloaded += len(mine)
                    oldest = min(
                        [state.complete_from] + [g["started_at"] for g in mine]
                    )
                    state = SyncState(oldest, True, len(got) < LIVE_PAGE_SIZE)
                    if not mine:
                        state = SyncState(state.complete_from, True, True)
                    continue
            except (RateLimited, ApiUnavailable) as e:
                logger.info(f"[VALORANT] {name}#{tag} older: {type(e).__name__}")
                break
            complete = True
            break
        if state is not None and source == "live":
            await repo.set_sync(puuid, state)
        rows = await repo.history(puuid, state.complete_from if state else "")
        if since:
            rows = [r for r in rows if r[1] >= since]
        games = await repo.games([mid for mid, _ in rows])
        act = None
        records = []
        for mid, _ in rows:
            game = games.get(mid)
            if game is None:
                continue
            if period == "act":
                act = act or game.get("season")
                if game.get("season") != act:
                    break
            record = rules.record_for(game, puuid)
            if record:
                records.append(record)
        latest = games.get(records[0]["meta"]["id"]) if records else None
        logger.info(
            f"[VALORANT] {name}#{tag} {period}: {downloaded} new game(s), "
            f"{len(records)} shown, complete={complete}"
            + (" (background)" if background else "")
        )
        return Sync(records, latest, complete, source)

    async def _stored_stats(
        self,
        name: str,
        tag: str,
        region: str,
        period: str,
        now: datetime,
        mmr: dict | None = None,
    ) -> StatsReport:
        """HenrikDev's stored list (it misses matches nobody fetched live), plus
        details for the newest DETAILED_MATCHES."""
        if mmr is None:
            payload, mmr = await asyncio.gather(
                self.api.matches(name, tag, region), self._rank(name, tag, region)
            )
        else:
            payload = await self.api.matches(name, tag, region)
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
        return StatsReport(
            name=shown[0],
            tag=shown[1],
            puuid=puuid,
            season=season,
            period=period,
            matches=recent,
            totals=rules.totals(recent),
            details=details,
            latest_details=raw.get(ids[0]) if ids else None,
            rank=self._parse_rank(mmr),
            details_skipped=skipped,
            source="stored",
        )

    async def mmr(
        self,
        name: str,
        tag: str,
        region: str,
        period: str = rules.DEFAULT_MMR_PERIOD,
        now: datetime | None = None,
    ) -> MMRReport:
        """Looks the player up and saves them for the leaderboard."""
        now = now or utcnow()
        current, recent, stored = await asyncio.gather(
            self.api.mmr(name, tag, region),
            self.api.mmr_history(name, tag, region),
            self.api.stored_mmr(name, tag, region),
        )
        rank = rules.parse_rank(current)
        await self.repo.save(name, tag, rank.name, rank.rr)
        history = rules.merge_history(recent, stored)
        hours = rules.period_hours(period) or 24
        summary = rules.summarize_mmr(history, now - timedelta(hours=hours))
        shown = rules.account_name(current) or (name, tag)
        return MMRReport(shown[0], shown[1], period, rank, summary, history)

    async def leaderboard(self) -> list[dict]:
        return rules.sort_leaderboard(await self.repo.all())

    async def remove(self, players: list[tuple[str, str]]) -> list[tuple[str, str]]:
        removed = await self.repo.delete_many(players)
        for name, tag in players:
            self.api.forget(name, tag)
        return removed

    async def refresh(
        self,
        now: datetime | None = None,
        region: str = rules.DEFAULT_REGION,
        pause: float = 0,
    ) -> RefreshResult:
        """Update stale ranks. A player is removed only when the API says they
        don't exist; other errors leave them for the next run."""
        now = now or utcnow()
        players = await self.repo.all()
        due = [
            p for p in players
            if rules.is_stale(p["last_updated"], now, REFRESH_AFTER_HOURS)
        ]  # fmt: skip
        result = RefreshResult(skipped=len(players) - len(due))
        for start in range(0, len(due), REFRESH_BATCH):
            batch = due[start : start + REFRESH_BATCH]
            answers = await asyncio.gather(
                *(self.api.mmr(p["name"], p["tag"], region) for p in batch),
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
                    updates.append((player["name"], player["tag"], rank.name, rank.rr))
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
