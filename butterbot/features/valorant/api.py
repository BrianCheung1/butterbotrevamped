"""HenrikDev Valorant API client: one shared session, a bounded cache, rate limiting."""

import asyncio
import os
import time

import aiohttp

from butterbot.core.cache import TTLCache
from butterbot.core.logger import setup_logger

logger = setup_logger("ValorantAPI")

API_BASE = "https://api.henrikdev.xyz/valorant"
MAX_PER_MINUTE = 30  # HenrikDev Basic key
MAX_CONCURRENT = 5
LIVE_PAGE_SIZE = 10  # the most /v4/matches returns per request
CACHE_SIZE = 500

TTL = {
    "mmr": 300,
    "mmr_history": 300,
    "stored_mmr": 600,
    "matches": 600,
    "match": 3600,  # finished matches never change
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


def _key(*parts: str) -> str:
    return ":".join(p.lower() for p in parts)


class HenrikClient:
    def __init__(self, api_key: str | None = None, session=None) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("VAL_KEY")
        self._session = session
        self._own_session = session is None
        self.cache = TTLCache(CACHE_SIZE)
        self.limiter = RateLimiter()
        self._semaphore = asyncio.Semaphore(MAX_CONCURRENT)
        self._inflight: dict[str, asyncio.Future] = {}
        # What HenrikDev last said is left this minute: (remaining, resets at).
        self._quota: tuple[int, float] | None = None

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

    async def _get(self, path: str, key: str, ttl: int) -> dict:
        if not self.configured:
            raise ValorantNotConfigured("VAL_KEY is not set")
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        # Two commands asking for the same thing share one request.
        if key in self._inflight:
            return await asyncio.shield(self._inflight[key])
        future = asyncio.get_running_loop().create_future()
        self._inflight[key] = future
        try:
            data = await self._request(path, key)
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

    async def _request(self, path: str, key: str) -> dict:
        await self.limiter.wait()
        async with self._semaphore:
            try:
                async with self._get_session().get(
                    f"{API_BASE}{path}", headers={"Authorization": self.api_key}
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

    # ---------------- Endpoints ----------------

    async def mmr(self, name: str, tag: str, region: str) -> dict:
        return await self._get(
            f"/v3/mmr/{region}/pc/{name}/{tag}",
            _key("mmr", region, name, tag),
            TTL["mmr"],
        )

    async def mmr_history(self, name: str, tag: str, region: str) -> dict:
        return await self._get(
            f"/v2/mmr-history/{region}/pc/{name}/{tag}",
            _key("mmr_history", region, name, tag),
            TTL["mmr_history"],
        )

    async def stored_mmr(self, name: str, tag: str, region: str) -> dict:
        return await self._get(
            f"/v2/stored-mmr-history/{region}/pc/{name}/{tag}",
            _key("stored_mmr", region, name, tag),
            TTL["stored_mmr"],
        )

    async def matches(self, name: str, tag: str, region: str) -> dict:
        return await self._get(
            f"/v1/stored-matches/{region}/{name}/{tag}",
            _key("matches", region, name, tag),
            TTL["matches"],
        )

    async def live_matches(
        self, name: str, tag: str, region: str, start: int = 0
    ) -> list[dict]:
        """One page of Competitive matches straight from Riot, newest first.
        Not cached: a page is about 5 MB, so callers keep only what they need."""
        if not self.configured:
            raise ValorantNotConfigured("VAL_KEY is not set")
        payload = await self._request(
            f"/v4/matches/{region}/pc/{name}/{tag}"
            f"?mode=competitive&size={LIVE_PAGE_SIZE}&start={start}",
            _key("live", region, name, tag, str(start)),
        )
        return payload.get("data") or []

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
            if kind != "match" and rest.endswith(f":{name}:{tag}"):
                self.cache.drop(key)
