"""A small in-memory cache: bounded in size, each entry with its own expiry."""

import time
from collections import OrderedDict


class TTLCache:
    """Newest `size` entries, each valid for its own number of seconds."""

    def __init__(self, size: int = 500, clock=time.monotonic) -> None:
        self.size = size
        self.clock = clock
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
        self._items[key] = (self.clock() + ttl, value)
        self._items.move_to_end(key)
        while len(self._items) > self.size:
            self._items.popitem(last=False)

    def drop(self, *keys: str) -> None:
        for key in keys:
            self._items.pop(key, None)

    def __len__(self) -> int:
        return len(self._items)
