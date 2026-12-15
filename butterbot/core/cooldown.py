"""Cooldown: how long until something keyed (a player, a board) may run again.

Used by Refresh buttons that call a rate-limited API: one shared cooldown per
thing looked up, so ten people refreshing the same player cost one lookup.
"""

import time
from collections.abc import Callable, Hashable


class Cooldown:
    def __init__(
        self, seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.seconds = seconds
        self.clock = clock
        self._last: dict[Hashable, float] = {}

    def left(self, key: Hashable) -> float:
        """Seconds until `key` may run again; 0 if it may now."""
        last = self._last.get(key)
        if last is None:
            return 0.0
        return max(0.0, last + self.seconds - self.clock())

    def clear(self, key: Hashable) -> None:
        """The run failed: let it be tried again at once."""
        self._last.pop(key, None)

    def start(self, key: Hashable) -> None:
        now = self.clock()
        # Forget long-finished cooldowns so the dict stays small.
        self._last = {k: t for k, t in self._last.items() if now - t < self.seconds}
        self._last[key] = now


def wait_text(seconds: float) -> str:
    """'1m 20s' or '45s'."""
    seconds = max(1, round(seconds))
    minutes, rest = divmod(seconds, 60)
    return f"{minutes}m {rest}s" if minutes else f"{rest}s"
