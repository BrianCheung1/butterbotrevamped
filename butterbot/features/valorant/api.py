"""HenrikDev Valorant API client: one shared session, a bounded cache, rate limiting."""

import asyncio
import heapq
import itertools
import os
import time

import aiohttp

from butterbot.core.cache import TTLCache
from butterbot.core.logger import setup_logger

logger = setup_logger("ValorantAPI")

API_BASE = "https://api.henrikdev.xyz/valorant"
# HenrikDev's limit for the key: 30 a minute on a Basic key. Set VAL_RATE_LIMIT
# in .env to what your key allows (e.g. 90 for an Advanced key).
MAX_PER_MINUTE = int(os.getenv("VAL_RATE_LIMIT") or 30)
# Background work leaves this many requests a minute for people's commands.
RESERVE = 10
NOW, LATER = 0, 1  # request priorities: someone is waiting / background
MAX_CONCURRENT = 5
LIVE_PAGE_SIZE = 10  # the most /v4/matches returns per request
HISTORY_SIZE = 20  # the most Riot's match list returns per request
CACHE_SIZE = 500
STALE_FOR = 3600  # how long past expiry an answer stays, for when the API is down

TTL = {
    "mmr": 300,
    "mmr_history": 300,
    "stored_mmr": 600,
    "matches": 600,
    "match": 3600,  # finished matches never change
    "account": 86400,
}


class ValorantError(Exception):
    """Base for errors shown to the user."""


class ValorantNotConfigured(ValorantError):
    pass


class PlayerNotFound(ValorantError):
    pass


class RateLimited(ValorantError):
    def __init__(self, retry_after: float = 60) -> None:
        self.retry_after = retry_after
        super().__init__(f"Rate limited, retry after {retry_after:.0f}s")


class ApiUnavailable(ValorantError):
    pass


class RateLimiter:
    """At most `limit` calls per `window` seconds. Sleeps outside the lock."""

    def __init__(self, limit: int = MAX_PER_MINUTE, window: float = 60) -> None:
        self.limit = limit
        self.window = window
        self._times: list[float] = []
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                self._times = [t for t in self._times if now - t < self.window]
                if len(self._times) < self.limit:
                    self._times.append(now)
                    return
                delay = self.window - (now - self._times[0])
            logger.warning(f"Valorant API limit reached, waiting {delay:.1f}s")
            await asyncio.sleep(delay)


def _retry_after(headers) -> float:
    for name in ("Retry-After", "x-ratelimit-reset"):
        try:
            return float(headers[name])
        except (KeyError, TypeError, ValueError):
            continue
    return 60.0


class PriorityLock:
    """One holder at a time; waiters go by (priority, arrival)."""

    def __init__(self) -> None:
        self._busy = False
        self._waiters: list[tuple[int, int, asyncio.Future]] = []
        self._order = itertools.count()

    async def acquire(self, priority: int = NOW) -> None:
        if not self._busy and not self._waiters:
            self._busy = True
            return
        future = asyncio.get_running_loop().create_future()
        heapq.heappush(self._waiters, (priority, next(self._order), future))
        try:
            await future
        except asyncio.CancelledError:
            if future.done() and not future.cancelled():
                self.release()  # woken, then cancelled: pass the turn on
            raise

    def release(self) -> None:
        while self._waiters:
            _, _, future = heapq.heappop(self._waiters)
            if not future.done():
                future.set_result(None)  # stays busy: the turn passes over
                return
        self._busy = False


def _key(*parts: str) -> str:
    return ":".join(p.lower() for p in parts)


def _player_path(
    version: str,
    endpoint: str,
    region: str,
    name: str,
    tag: str,
    puuid: str | None,
    platform: bool = True,
) -> str:
    """The by-puuid route when the puuid is known (the API skips looking the
    Riot ID up, and a renamed player still works), else the by-name route."""
    pc = "/pc" if platform else ""
    if puuid:
        return f"/{version}/by-puuid/{endpoint}/{region}{pc}/{puuid}"
    return f"/{version}/{endpoint}/{region}{pc}/{name}/{tag}"


class HenrikClient:
    def __init__(self, api_key: str | None = None, session=None) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("VAL_KEY")
        self._session = session
        self._own_session = session is None
        self.cache = TTLCache(CACHE_SIZE, stale_for=STALE_FOR)
        self.limiter = RateLimiter()
        self._semaphore = asyncio.Semaphore(MAX_CONCURRENT)
        self._inflight: dict[str, asyncio.Future] = {}
        # What HenrikDev last said is left this minute: (remaining, resets at).
        self._quota: tuple[int, float] | None = None
        # Live game data goes out one request at a time, people's first.
        self._turn = PriorityLock()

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
                timeout=aiohttp.ClientTimeout(total=15)
            )
        return self._session

    async def _get(
        self, path: str, key: str, ttl: int, fresh: bool = False, keep: bool = True
    ) -> dict:
        """`fresh` (a Refresh button) asks the API even if the cache has an
        answer; the cached copy stays as the fallback if the API is down.
        `keep=False` uses a cached answer but doesn't cache a new one (a big
        answer read once, like a background job's)."""
        if not self.configured:
            raise ValorantNotConfigured("VAL_KEY is not set")
        cached = None if fresh else self.cache.get(key)
        if cached is not None:
            return cached
        # Two commands asking for the same thing share one request.
        if key in self._inflight:
            return await asyncio.shield(self._inflight[key])
        future = asyncio.get_running_loop().create_future()
        self._inflight[key] = future
        try:
            data = await self._request(path, key)
            if keep:
                self.cache.set(key, data, ttl)
            future.set_result(data)
            return data
        except asyncio.CancelledError:
            future.cancel()
            raise
        except Exception as e:
            future.set_exception(e)
            future.exception()  # mark retrieved if nobody else awaits it
            raise
        finally:
            self._inflight.pop(key, None)

    async def _request(self, path: str, key: str, body: dict | None = None) -> dict:
        await self.limiter.wait()
        async with self._semaphore:
            session = self._get_session()
            url, headers = f"{API_BASE}{path}", {"Authorization": self.api_key}
            try:
                async with (
                    session.post(url, headers=headers, json=body)
                    if body is not None
                    else session.get(url, headers=headers)
                ) as response:
                    self._read_quota(response.headers)
                    if response.status == 200:
                        return await response.json()
                    if response.status == 404:
                        raise PlayerNotFound(key)
                    if response.status == 429:
                        raise RateLimited(_retry_after(response.headers))
                    logger.error(f"Valorant API {response.status} for {path}")
                    raise ApiUnavailable(f"status {response.status}")
            except (aiohttp.ClientError, TimeoutError) as e:
                stale = self.cache.get(key, allow_stale=True)
                if stale is not None:
                    logger.warning(f"Valorant API unreachable, using stale {key}")
                    return stale
                raise ApiUnavailable(str(e) or type(e).__name__) from e

    def _read_quota(self, headers) -> None:
        try:
            remaining = int(headers.get("x-ratelimit-remaining"))
            reset = float(headers.get("x-ratelimit-reset", 60))
        except (TypeError, ValueError):
            return
        self._quota = (remaining, time.monotonic() + reset)

    def quota_resets_in(self) -> float:
        """Seconds until HenrikDev's minute resets; 0 if unknown or already reset."""
        if self._quota is None:
            return 0.0
        return max(0.0, self._quota[1] - time.monotonic())

    def quota_left(self) -> int | None:
        """Requests HenrikDev says are left this minute; None if unknown or reset.
        A live page costs 1 plus 1 per match HenrikDev hasn't cached (up to 11)."""
        if self._quota is None or time.monotonic() >= self._quota[1]:
            return None
        return self._quota[0]

    async def _queued(
        self, path: str, key: str, cost: int, priority: int, body: dict | None = None
    ) -> dict:
        """A request for live game data. Requests take turns (people's first),
        and each waits for HenrikDev's minute to reset rather than being sent
        when it might not fit. A 429 anyway: wait for the reset and retry."""
        if not self.configured:
            raise ValorantNotConfigured("VAL_KEY is not set")
        floor = 0 if priority == NOW else RESERVE
        for attempt in range(3):
            while True:
                await self._turn.acquire(priority)
                left = self.quota_left()
                if left is None or left - cost >= floor:
                    break
                # Doesn't fit this minute: let others (who may fit) go, then retry.
                self._turn.release()
                await asyncio.sleep(self.quota_resets_in() + 0.5)
            try:
                return await self._request(path, key, body)
            except RateLimited as e:
                if attempt == 2:
                    raise
                self._quota = (0, time.monotonic() + e.retry_after)
            finally:
                self._turn.release()
        raise AssertionError("unreachable")

    # ---------------- Endpoints ----------------

    # Cache keys stay by name and tag, so forget() can drop a player's entries.

    async def mmr(
        self,
        name: str,
        tag: str,
        region: str,
        puuid: str | None = None,
        fresh: bool = False,
    ) -> dict:
        return await self._get(
            _player_path("v3", "mmr", region, name, tag, puuid),
            _key("mmr", region, name, tag),
            TTL["mmr"],
            fresh,
        )

    async def mmr_history(
        self,
        name: str,
        tag: str,
        region: str,
        puuid: str | None = None,
        fresh: bool = False,
    ) -> dict:
        return await self._get(
            _player_path("v2", "mmr-history", region, name, tag, puuid),
            _key("mmr_history", region, name, tag),
            TTL["mmr_history"],
            fresh,
        )

    async def stored_mmr(
        self,
        name: str,
        tag: str,
        region: str,
        puuid: str | None = None,
        fresh: bool = False,
    ) -> dict:
        return await self._get(
            _player_path("v2", "stored-mmr-history", region, name, tag, puuid),
            _key("stored_mmr", region, name, tag),
            TTL["stored_mmr"],
            fresh,
        )

    async def matches(
        self,
        name: str,
        tag: str,
        region: str,
        puuid: str | None = None,
        fresh: bool = False,
        keep: bool = True,
    ) -> dict:
        """HenrikDev's stored Competitive matches (the API filters the mode, so
        deathmatches and unrated games aren't downloaded). Years of games, a
        few MB once read: `keep=False` doesn't cache it."""
        path = _player_path("v1", "stored-matches", region, name, tag, puuid, False)
        return await self._get(
            f"{path}?mode=competitive",
            _key("matches", region, name, tag),
            TTL["matches"],
            fresh,
            keep,
        )

    async def account(self, name: str, tag: str) -> dict:
        return await self._get(
            f"/v1/account/{name}/{tag}", _key("account", name, tag), TTL["account"]
        )

    async def account_by_puuid(self, puuid: str) -> dict:
        """The account's current name and tag (a renamed linked player)."""
        return await self._get(
            f"/v1/by-puuid/account/{puuid}", _key("account", puuid), TTL["account"]
        )

    async def history(
        self, puuid: str, region: str, start: int, priority: int = NOW
    ) -> dict:
        """Riot's Competitive match list: HISTORY_SIZE ids from `start`, newest
        first, with start times. About 2 requests."""
        query = f"?startIndex={start}&endIndex={start + HISTORY_SIZE}&queue=competitive"
        return await self._queued(
            "/v1/raw",
            _key("history", region, puuid, str(start)),
            2,
            priority,
            body={"type": "matchhistory", "value": puuid, "region": region,
                  "queries": query},
        )  # fmt: skip

    async def live_matches(
        self,
        name: str,
        tag: str,
        region: str,
        start: int = 0,
        priority: int = NOW,
        cost: int = 1 + LIVE_PAGE_SIZE,
        puuid: str | None = None,
    ) -> list[dict]:
        """Ten Competitive games straight from Riot, newest first, from
        position `start`. Costs 1 plus 1 per game HenrikDev hasn't cached. Not
        cached here: a page is about 5 MB, so callers keep only what they need."""
        payload = await self._queued(
            _player_path("v4", "matches", region, name, tag, puuid)
            + f"?mode=competitive&size={LIVE_PAGE_SIZE}&start={start}",
            _key("live", region, name, tag, str(start)),
            cost,
            priority,
        )
        return payload.get("data") or []

    async def game(self, match_id: str, region: str, priority: int = NOW) -> dict:
        """One full game (v4). About 2 requests."""
        payload = await self._queued(
            f"/v4/match/{region}/{match_id}", _key("game", match_id), 2, priority
        )
        return payload.get("data") or {}

    async def match(self, match_id: str) -> dict:
        return await self._get(
            f"/v2/match/{match_id}", _key("match", match_id), TTL["match"]
        )

    async def matches_by_id(self, match_ids: list[str]) -> dict[str, dict | None]:
        """Match details for each id; None where it couldn't be fetched."""
        ids = list(dict.fromkeys(m for m in match_ids if m))
        results = await asyncio.gather(
            *(self.match(m) for m in ids), return_exceptions=True
        )
        out = {}
        for match_id, result in zip(ids, results, strict=True):
            if isinstance(result, RateLimited):
                raise result
            if isinstance(result, Exception):
                logger.warning(f"Match {match_id} unavailable: {type(result).__name__}")
                out[match_id] = None
            else:
                out[match_id] = result
        return out

    def forget(self, name: str, tag: str) -> None:
        """Drop everything cached for a player, in every region."""
        name, tag = name.lower(), tag.lower()
        for key in list(self.cache._items):
            kind, _, rest = key.partition(":")
            player = rest == f"{name}:{tag}" or rest.endswith(f":{name}:{tag}")
            if kind != "match" and player:  # account keys have no region
                self.cache.drop(key)
