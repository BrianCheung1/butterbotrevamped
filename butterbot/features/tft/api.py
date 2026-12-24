"""Riot's TFT API (the owner's personal key, RIOT_KEY in .env) and Community
Dragon's static data. One shared session, a small cache and Riot's two limits."""

import asyncio
import os
import time
from urllib.parse import quote

import aiohttp

from butterbot.core.cache import TTLCache
from butterbot.core.logger import setup_logger

logger = setup_logger("TftAPI")

# Region choice -> (platform for league, cluster for accounts and matches).
REGIONS = {
    "na": ("na1", "americas"),
    "br": ("br1", "americas"),
    "lan": ("la1", "americas"),
    "las": ("la2", "americas"),
    "euw": ("euw1", "europe"),
    "eune": ("eun1", "europe"),
    "tr": ("tr1", "europe"),
    "kr": ("kr", "asia"),
    "jp": ("jp1", "asia"),
    "oce": ("oc1", "sea"),
}
DEFAULT_REGION = "na"
# account-v1 answers only on americas, asia and europe; any of them finds every
# account, so lookups by Riot ID use one (OCE's "sea" cluster would refuse them).
ACCOUNT_HOST = "https://americas.api.riotgames.com"
# A personal key's limits: (requests, seconds). Background work leaves RESERVE
# of the longer window for people's commands.
LIMITS = ((20, 1.0), (100, 120.0))
RESERVE = 20
NOW, LATER = 0, 1  # someone is waiting / background
CDRAGON = "https://raw.communitydragon.org/latest/cdragon/tft/en_us.json"
# Seconds each answer is cached. Matches aren't (0): the compact game is saved.
TTL = {"account": 86400, "ids": 120, "match": 0, "league": 300}


class TftError(Exception):
    """Base for errors shown to the user."""


class TftNotConfigured(TftError):
    pass


class PlayerNotFound(TftError):
    pass


class RateLimited(TftError):
    def __init__(self, retry_after: float = 10) -> None:
        self.retry_after = retry_after
        super().__init__(f"Rate limited, retry after {retry_after:.0f}s")


class ApiUnavailable(TftError):
    pass


class KeyExpired(ApiUnavailable):
    """401/403: RIOT_KEY is wrong or has expired (a dev key lasts a day), so
    every request fails the same way until the owner renews it."""


class Limiter:
    """Riot's limits: at most `n` requests per `seconds`, for each window."""

    def __init__(self, limits=LIMITS, reserve: int = RESERVE, clock=time.monotonic):
        self.limits = limits
        self.reserve = reserve
        self.clock = clock
        self._sent: list[float] = []
        self._paused_until = 0.0  # after a 429, nothing goes out until then
        self._lock = asyncio.Lock()

    def pause(self, seconds: float) -> None:
        """Riot said 429: hold every request for Retry-After seconds."""
        self._paused_until = max(self._paused_until, self.clock() + seconds)

    def _delay(self, priority: int) -> float:
        """Seconds until one more request fits (0: now)."""
        now = self.clock()
        if now < self._paused_until:
            return self._paused_until - now
        longest = max(seconds for _, seconds in self.limits)
        self._sent = [t for t in self._sent if now - t < longest]
        delay = 0.0
        for n, seconds in self.limits:
            # Background work stops short of the longest window's limit.
            room = n - (self.reserve if priority == LATER and seconds == longest else 0)
            recent = [t for t in self._sent if now - t < seconds]
            if len(recent) >= room:
                delay = max(delay, seconds - (now - recent[len(recent) - room]))
        return delay

    async def wait(self, priority: int = NOW) -> None:
        while True:
            async with self._lock:
                delay = self._delay(priority)
                if delay <= 0:
                    self._sent.append(self.clock())
                    return
            await asyncio.sleep(delay)


def region_hosts(region: str) -> tuple[str, str]:
    """(platform host, cluster host) for a region choice."""
    platform, cluster = REGIONS.get(region, REGIONS[DEFAULT_REGION])
    return (
        f"https://{platform}.api.riotgames.com",
        f"https://{cluster}.api.riotgames.com",
    )


class RiotClient:
    def __init__(self, api_key: str | None = None, session=None) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("RIOT_KEY")
        self._session = session
        self._own_session = session is None
        self.cache = TTLCache(1000)
        self.limiter = Limiter()

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def close(self) -> None:
        if self._own_session and self._session is not None:
            await self._session.close()
            self._session = None

    def _get_session(self):
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=20)
            )
        return self._session

    async def _get(self, url: str, kind: str, priority: int = NOW):
        if not self.configured:
            raise TftNotConfigured("RIOT_KEY is not set")
        if (cached := self.cache.get(url)) is not None:
            return cached
        await self.limiter.wait(priority)
        try:
            async with self._get_session().get(
                url, headers={"X-Riot-Token": self.api_key}
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    if TTL[kind]:
                        self.cache.set(url, data, TTL[kind])
                    return data
                if response.status in (400, 404):  # 400: a Riot ID it can't read
                    raise PlayerNotFound(kind)
                if response.status == 429:
                    retry = float(response.headers.get("Retry-After") or 10)
                    self.limiter.pause(retry)
                    raise RateLimited(retry)
                # 401/403: the key is wrong or has expired.
                logger.error(
                    f"Riot API {response.status} for {kind}"
                    + (
                        ": RIOT_KEY has expired or is wrong (a dev key lasts a day)"
                        if response.status in (401, 403)
                        else ""
                    )
                )
                if response.status in (401, 403):
                    raise KeyExpired(f"status {response.status}")
                raise ApiUnavailable(f"status {response.status}")
        except (aiohttp.ClientError, TimeoutError) as e:
            raise ApiUnavailable(str(e) or type(e).__name__) from e

    async def account(self, name: str, tag: str, region: str) -> dict:
        """{puuid, gameName, tagLine} for a Riot ID (any region's account)."""
        return await self._get(
            f"{ACCOUNT_HOST}/riot/account/v1/accounts/by-riot-id/{quote(name, safe='')}/{quote(tag, safe='')}",
            "account",
        )

    async def account_by_puuid(self, puuid: str) -> dict:
        """{puuid, gameName, tagLine} now (a renamed linked player)."""
        return await self._get(
            f"{ACCOUNT_HOST}/riot/account/v1/accounts/by-puuid/{quote(puuid, safe='')}",
            "account",
        )

    async def match_ids(
        self, puuid: str, region: str, count: int = 20, priority: int = NOW
    ) -> list[str]:
        """The player's newest match ids, newest first."""
        _, cluster = region_hosts(region)
        return await self._get(
            f"{cluster}/tft/match/v1/matches/by-puuid/{puuid}/ids?count={count}",
            "ids",
            priority,
        )

    async def match(self, match_id: str, region: str, priority: int = NOW) -> dict:
        _, cluster = region_hosts(region)
        return await self._get(
            f"{cluster}/tft/match/v1/matches/{match_id}", "match", priority
        )

    async def league(self, puuid: str, region: str, priority: int = NOW) -> list[dict]:
        """The player's ranked entries (one per ranked queue they've played)."""
        platform, _ = region_hosts(region)
        return await self._get(
            f"{platform}/tft/league/v1/by-puuid/{puuid}", "league", priority
        )

    async def static_data(self) -> bytes:
        """Community Dragon's TFT data (about 24 MB; no key needed)."""
        try:
            async with self._get_session().get(
                CDRAGON, timeout=aiohttp.ClientTimeout(total=120)
            ) as response:
                if response.status != 200:
                    raise ApiUnavailable(f"Community Dragon {response.status}")
                return await response.read()
        except (aiohttp.ClientError, TimeoutError) as e:
            raise ApiUnavailable(str(e) or type(e).__name__) from e
