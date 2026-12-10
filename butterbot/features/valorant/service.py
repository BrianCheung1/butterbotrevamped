"""Valorant lookups, the leaderboard and the background rank refresh."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta

from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.features.valorant import rules
from butterbot.features.valorant.api import (
    LIVE_PAGE_SIZE,
    ApiUnavailable,
    HenrikClient,
    PlayerNotFound,
    RateLimited,
    ValorantError,
)
from butterbot.features.valorant.repository import (
    MatchRepository,
    PlayerRepository,
    SyncState,
)

logger = setup_logger("Valorant")

DETAILED_MATCHES = 15  # match details for the stored-list fallback
MAX_PAGES = 10  # live pages (10 matches each) per lookup; the rest load next time
# A page can cost up to 11 requests; stop paging below this many left this minute,
# so other commands still work. The next lookup carries on from there.
PAGE_RESERVE = 15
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
    records: list[dict]  # every saved match for the player, newest first
    latest: dict | None  # the newest raw v4 match, for the scoreboard
    complete: bool  # the whole period is loaded
    complete_from: datetime | None
    source: str


def _out_of_quota(api) -> bool:
    left = getattr(api, "quota_left", lambda: None)()
    return left is not None and left < PAGE_RESERVE


class ValorantService:
    def __init__(
        self,
        api: HenrikClient,
        repo: PlayerRepository,
        matches: MatchRepository | None = None,
    ) -> None:
        self.api = api
        self.repo = repo
        self.matches = matches  # None: use HenrikDev's stored list only
        self._locks: dict[str, asyncio.Lock] = {}

    async def _rank(self, name: str, tag: str, region: str) -> dict | None:
        """The v3 mmr payload, or None: stats still work without it."""
        try:
            return await self.api.mmr(name, tag, region)
        except ValorantError as e:
            logger.info(f"[VALORANT] {name}#{tag} rank unavailable: {type(e).__name__}")
            return None

    async def stats(
        self,
        name: str,
        tag: str,
        region: str,
        period: str = rules.DEFAULT_PERIOD,
        now: datetime | None = None,
    ) -> StatsReport:
        """Every Competitive match in the period. Matches come live from Riot
        and are saved, so a repeat lookup only fetches what's new."""
        now = now or utcnow()
        if self.matches is None:
            return await self._stored_stats(name, tag, region, period, now)
        first, mmr = await asyncio.gather(
            self._first_page(name, tag, region), self._rank(name, tag, region)
        )
        account = ((mmr or {}).get("data") or {}).get("account") or {}
        puuid = account.get("puuid")
        if puuid is None and isinstance(first, list):
            for m in first:
                me = rules.v4_player(m, name=name, tag=tag)
                if me:
                    puuid = me.get("puuid")
                    break
        if puuid is None:
            # No live page and no rank: HenrikDev's stored list is all that's left.
            return await self._stored_stats(name, tag, region, period, now, mmr)
        lock = self._locks.setdefault(puuid, asyncio.Lock())
        async with lock:
            sync = await self._sync(name, tag, region, puuid, first, period, now)
        if not sync.records and sync.source == "saved":
            return await self._stored_stats(name, tag, region, period, now, mmr)
        if not sync.records:
            raise NoMatches(f"No Competitive matches found for **{name}#{tag}**.")
        recent, season = rules.select_period(sync.records, period, now)
        if not recent:
            raise NoMatches(
                f"**{name}#{tag}** has no Competitive matches "
                f"({rules.period_label(period).lower()})."
            )
        details = {}
        for r in recent:
            detail = rules.record_detail(r)
            if detail:
                details[r["meta"]["id"]] = detail
        latest = (
            rules.v4_scoreboard(sync.latest)
            if sync.latest
            and (sync.latest.get("metadata") or {}).get("match_id")
            == recent[0]["meta"]["id"]
            else None
        )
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
            latest_details=latest,
            rank=self._parse_rank(mmr),
            complete_from=None if sync.complete else sync.complete_from,
            source=sync.source,
        )

    async def _first_page(self, name, tag, region) -> list[dict] | ValorantError:
        """The newest live page, or the error (not found is raised)."""
        try:
            return await self.api.live_matches(name, tag, region, 0)
        except PlayerNotFound:
            raise
        except (RateLimited, ApiUnavailable) as e:
            logger.info(f"[VALORANT] live matches unavailable: {type(e).__name__}")
            return e

    @staticmethod
    def _parse_rank(mmr: dict | None) -> rules.Rank | None:
        if not mmr:
            return None
        try:
            return rules.parse_rank(mmr)
        except ValueError:
            return None

    def _needs_older(
        self, oldest: dict | None, period: str, act: str | None, now: datetime
    ) -> bool:
        """Whether matches older than `oldest` (the oldest complete one) can
        still be in the period."""
        if oldest is None:
            return False
        if period == "all":
            return True
        if period == "act":
            return (oldest["meta"].get("season") or {}).get("short") == act
        hours = rules.period_hours(period) or 0
        return rules.parse_time(oldest["meta"]["started_at"]) >= now - timedelta(
            hours=hours
        )

    async def _sync(
        self,
        name: str,
        tag: str,
        region: str,
        puuid: str,
        first: list[dict] | ValorantError,
        period: str,
        now: datetime,
    ) -> Sync:
        """Save new matches from the top of the history, then go further back
        until the period is covered, the history ends or MAX_PAGES is used.
        Invariant: every match from state.complete_from to the newest is saved."""
        repo = self.matches
        state = await repo.sync_state(puuid)
        if isinstance(first, ValorantError):
            records = await repo.load(puuid)
            return Sync(
                records,
                None,
                complete=False,
                complete_from=rules.parse_time(state.complete_from) if state else None,
                source="saved",
            )
        known = await repo.ids(puuid)
        act = None
        if first:
            act = ((first[0].get("metadata") or {}).get("season") or {}).get("short")
        pages, page, offset = 1, first, 0
        fetched: list[dict] = []
        connected = reached_end = False
        busy = False
        # 1. New matches, newest first, until one we already have.
        while True:
            records = [r for r in (rules.from_v4(m, puuid) for m in page) if r]
            fresh = [r for r in records if r["meta"]["id"] not in known]
            await repo.save(puuid, fresh)
            fetched += records
            if len(fresh) < len(records):
                connected = True
                break
            if len(page) < LIVE_PAGE_SIZE:
                connected = reached_end = True
                break
            if pages >= MAX_PAGES or not self._needs_older(
                records[-1] if records else None, period, act, now
            ):
                break
            offset += len(page)
            if _out_of_quota(self.api):
                break
            try:
                page = await self.api.live_matches(name, tag, region, offset)
            except (RateLimited, ApiUnavailable):
                busy = True
                break
            pages += 1
        if connected and state:
            complete_from = state.complete_from
            reached_end = reached_end or state.reached_end
        elif fetched:
            complete_from = min(r["meta"]["started_at"] for r in fetched)
        else:
            complete_from = now.strftime("%Y-%m-%dT%H:%M:%S.000Z")
            reached_end = True
        # 2. Older matches, while the period needs them.
        all_records = await repo.load(puuid)

        def oldest_complete() -> dict | None:
            inside = [
                r for r in all_records if r["meta"]["started_at"] >= complete_from
            ]
            return inside[-1] if inside else None

        while (
            not reached_end
            and not busy
            and self._needs_older(oldest_complete(), period, act, now)
        ):
            if pages >= MAX_PAGES or _out_of_quota(self.api):
                break
            offset = await repo.count_from(puuid, complete_from)
            try:
                page = await self.api.live_matches(name, tag, region, offset)
            except (RateLimited, ApiUnavailable):
                busy = True
                break
            pages += 1
            records = [r for r in (rules.from_v4(m, puuid) for m in page) if r]
            await repo.save(puuid, records)
            if records:
                complete_from = min(
                    complete_from, min(r["meta"]["started_at"] for r in records)
                )
            if len(page) < LIVE_PAGE_SIZE:
                reached_end = True
            all_records = await repo.load(puuid)
        await repo.set_sync(puuid, SyncState(complete_from, reached_end))
        complete = reached_end or not self._needs_older(
            oldest_complete(), period, act, now
        )
        logger.info(
            f"[VALORANT] {name}#{tag} synced: {pages} page(s), "
            f"{len(all_records)} saved, complete={complete}"
        )
        return Sync(
            all_records,
            first[0] if first else None,
            complete=complete,
            complete_from=rules.parse_time(complete_from),
            source="live",
        )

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
