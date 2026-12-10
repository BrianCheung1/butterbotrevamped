"""Valorant lookups, the leaderboard and the background rank refresh."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta

from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.features.valorant import rules
from butterbot.features.valorant.api import (
    HenrikClient,
    PlayerNotFound,
    RateLimited,
    ValorantError,
)
from butterbot.features.valorant.repository import PlayerRepository

logger = setup_logger("Valorant")

DETAILED_MATCHES = 15  # match details per /valorant stats (rate limit is 30/min)
REFRESH_AFTER_HOURS = 2
REFRESH_BATCH = 5


class NoMatches(ValorantError):
    """Nothing to show; the message is shown to the user."""


@dataclass
class StatsReport:
    name: str
    tag: str
    puuid: str | None
    season: str
    hours: int
    matches: list[dict]  # v1 stored matches in the window, newest first
    totals: rules.Totals
    details: dict[str, rules.MatchDetail]  # match id -> parsed details
    latest_details: dict | None  # raw v2 match for the scoreboard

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
    hours: int
    rank: rules.Rank
    summary: rules.MMRSummary | None


@dataclass
class RefreshResult:
    updated: int = 0
    removed: int = 0
    kept: int = 0  # API errors: left alone for next time
    skipped: int = 0
    rate_limited: bool = False


class ValorantService:
    def __init__(self, api: HenrikClient, repo: PlayerRepository) -> None:
        self.api = api
        self.repo = repo

    async def stats(
        self, name: str, tag: str, region: str, hours: int, now: datetime | None = None
    ) -> StatsReport:
        now = now or utcnow()
        payload = await self.api.matches(name, tag, region)
        matches = payload.get("data") or []
        if not matches:
            raise NoMatches(f"No matches found for {name}#{tag}.")
        puuid = (matches[0].get("stats") or {}).get("puuid")
        competitive = rules.filter_matches(matches, mode="Competitive")
        season = rules.latest_season(competitive)
        if not season:
            raise NoMatches(f"No Competitive matches found for {name}#{tag}.")
        recent = rules.filter_matches(
            competitive, season=season, since=now - timedelta(hours=hours)
        )
        if not recent:
            raise NoMatches(
                f"No Competitive matches in the last {hours} hours for {name}#{tag}."
            )
        ids = [(m.get("meta") or {}).get("id") for m in recent[:DETAILED_MATCHES]]
        raw = await self.api.matches_by_id(ids)
        details = {mid: rules.match_detail(d) for mid, d in raw.items() if d}
        return StatsReport(
            name=name,
            tag=tag,
            puuid=puuid,
            season=season,
            hours=hours,
            matches=recent,
            totals=rules.totals(recent),
            details=details,
            latest_details=raw.get(ids[0]) if ids else None,
        )

    async def mmr(
        self, name: str, tag: str, region: str, hours: int, now: datetime | None = None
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
        summary = rules.summarize_mmr(history, now - timedelta(hours=hours))
        return MMRReport(name, tag, hours, rank, summary)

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
