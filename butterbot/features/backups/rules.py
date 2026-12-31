"""Database backups posted to Discord: what a snapshot is and its limits.
No Discord, no database."""

from dataclasses import dataclass, field
from datetime import datetime

# Discord's upload limit without server boosts is 20 MiB (it was 10 MB until
# 2026); leave room for the message around the file. If Discord refuses a
# part as too big, the post is tried again in parts of the old size.
MAX_UPLOAD = 20_000_000
OLD_UPLOAD = 9_500_000
# A bigger backup is split into numbered parts, one message each; past this
# many it's time to move backups somewhere bigger.
MAX_PARTS = 10

LARGEST = 3  # tables listed by size


@dataclass(frozen=True)
class Snapshot:
    data: bytes  # the gzipped database
    raw_size: int  # bytes before compressing
    made_at: datetime
    counts: dict[str, int] = field(default_factory=dict)  # COUNTS' keys
    largest: list[tuple[str, int]] = field(default_factory=list)  # (table, bytes)

    @property
    def players(self) -> int:
        return self.counts.get("players", 0)

    @property
    def size(self) -> int:
        return len(self.data)

    def part_count(self, limit: int | None = None) -> int:
        return max(1, -(-self.size // (limit or MAX_UPLOAD)))

    def fits(self, limit: int | None = None) -> bool:
        return self.part_count(limit) <= MAX_PARTS

    def filename(self) -> str:
        return f"butterbot-{self.made_at:%Y-%m-%d-%H%M}.db.gz"

    def parts(self, limit: int | None = None) -> list[tuple[str, bytes]]:
        """(filename, bytes) to upload: the whole file when it fits in one,
        otherwise `limit`-sized pieces named .001, .002, ... (joined back
        with `cat`, or opened as one by 7-Zip)."""
        limit = limit or MAX_UPLOAD
        if self.part_count(limit) == 1:
            return [(self.filename(), self.data)]
        return [
            (f"{self.filename()}.{i + 1:03}", self.data[start : start + limit])
            for i, start in enumerate(range(0, self.size, limit))
        ]


def size_text(size: int) -> str:
    if size < 1_000_000:
        return f"{size / 1000:.0f} KB"
    return f"{size / 1_000_000:.1f} MB"


def change(key: str, now: dict[str, int], before: dict | None) -> str:
    """ " (+42)" or " (-3)" since the last backup; "" when it's the same, or
    there's nothing to compare with."""
    if not before or key not in before or key not in now:
        return ""
    moved = now[key] - before[key]
    if not moved:
        return ""
    return f" ({moved:+,})"
