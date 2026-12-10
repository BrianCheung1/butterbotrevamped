"""Recent messages with attachments, so a delete log can still show them."""

from collections import OrderedDict
from dataclasses import dataclass


@dataclass
class CachedMessage:
    content: str
    attachments: list[str]


class MessageCache:
    """Keeps the newest `limit` messages; adding past the limit drops the oldest."""

    def __init__(self, limit: int = 2000) -> None:
        self.limit = limit
        self._items: OrderedDict[int, CachedMessage] = OrderedDict()

    def add(self, message_id: int, item: CachedMessage) -> None:
        self._items[message_id] = item
        self._items.move_to_end(message_id)
        while len(self._items) > self.limit:
            self._items.popitem(last=False)

    def get(self, message_id: int) -> CachedMessage | None:
        return self._items.get(message_id)

    def edit(self, message_id: int, content: str) -> None:
        if message_id in self._items:
            self._items[message_id].content = content

    def pop(self, message_id: int) -> CachedMessage | None:
        return self._items.pop(message_id, None)

    def clear(self) -> None:
        self._items.clear()

    def __len__(self) -> int:
        return len(self._items)
