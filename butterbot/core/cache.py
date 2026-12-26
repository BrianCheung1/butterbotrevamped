"""A small in-memory cache: bounded in size, each entry with its own expiry.
`save` and `load` carry its live entries over a restart (a JSON file);
`keep`/`kept` do the same for any other data JSON can hold."""

import asyncio
import json
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path


class TTLCache:
    """Newest `size` entries, each valid for its own number of seconds. An
    expired entry stays as a fallback (`allow_stale`) until `stale_for`
    seconds past its expiry (None: until newer entries push it out)."""

    def __init__(
        self, size: int = 500, clock=time.monotonic, stale_for: float | None = None
    ) -> None:
        self.size = size
        self.clock = clock
        self.stale_for = stale_for
        self._items: OrderedDict[str, tuple[float, object]] = OrderedDict()

    def get(self, key: str, allow_stale: bool = False):
        item = self._items.get(key)
        if item is None:
            return None
        expires, value = item
        if not allow_stale and self.clock() >= expires:
            return None
        self._items.move_to_end(key)
        return value

    def set(self, key: str, value, ttl: float) -> None:
        now = self.clock()
        self._items[key] = (now + ttl, value)
        self._items.move_to_end(key)
        if self.stale_for is not None:  # free fallbacks too old to use
            for old in [k for k, (expires, _) in self._items.items()
                        if expires + self.stale_for <= now]:  # fmt: skip
                del self._items[old]
        while len(self._items) > self.size:
            self._items.popitem(last=False)

    def drop(self, *keys: str) -> None:
        for key in keys:
            self._items.pop(key, None)

    def __len__(self) -> int:
        return len(self._items)

    def save(self, path: Path, keep: Callable[[str], bool] = lambda key: True) -> int:
        """Write the entries still valid (and `keep`-ed) to `path` with how
        long each has left; returns how many. A value JSON can't hold is
        skipped. Blocking: run it in a thread."""
        now = self.clock()
        items = []
        for key, (expires, value) in self._items.items():
            if expires <= now or not keep(key):
                continue
            try:
                json.dumps(value)
            except (TypeError, ValueError):
                continue
            items.append([key, expires - now, value])
        write_json(path, {"saved": time.time(), "items": items})
        return len(items)

    def load(self, path: Path) -> int:
        """Read entries `save` wrote, less the time since (a missing or broken
        file loads nothing); returns how many are still valid. Blocking."""
        try:
            data = json.loads(path.read_text())
            gone = max(0.0, time.time() - float(data["saved"]))
            items = list(data["items"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0
        loaded = 0
        for key, left, value in items:
            if left - gone > 0:
                self.set(key, value, left - gone)
                loaded += 1
        return loaded


def write_json(path: Path, data) -> None:
    """Write `data` to `path` as JSON through a temporary file, so a stop
    halfway never leaves a broken file. Blocking."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data))
    temp.replace(path)


# Where caches wait out a restart (gitignored, next to the database).
CACHE_DIR = Path(__file__).resolve().parents[2] / "database" / "cache"


async def restore(cache: TTLCache, name: str) -> int:
    """At startup: the entries `stash` kept from before the restart."""
    return await asyncio.to_thread(cache.load, CACHE_DIR / f"{name}.json")


async def stash(
    cache: TTLCache, name: str, keep: Callable[[str], bool] = lambda key: True
) -> int:
    """At shutdown: keep the live entries for the next start, so the first
    lookups after a deploy don't all go to the API again."""
    return await asyncio.to_thread(cache.save, CACHE_DIR / f"{name}.json", keep)


async def keep(name: str, data) -> None:
    """At shutdown: keep worked-out data (JSON) for the next start."""
    await asyncio.to_thread(write_json, CACHE_DIR / f"{name}.json", data)


async def kept(name: str):
    """At startup: what `keep` saved, or None (no file, or a broken one)."""

    def read():
        try:
            return json.loads((CACHE_DIR / f"{name}.json").read_text())
        except (OSError, ValueError):
            return None

    return await asyncio.to_thread(read)
