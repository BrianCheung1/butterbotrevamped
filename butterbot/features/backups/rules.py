"""Database backups posted to Discord: what a snapshot is and its limits.
No Discord, no database."""

from dataclasses import dataclass
from datetime import datetime

# Discord's upload limit without server boosts is 10 MB; leave room for the
# message around the file.
MAX_UPLOAD = 9_500_000
# A bigger backup is split into numbered parts, one message each; past this
# many it's time to move backups somewhere bigger.
MAX_PARTS = 10


@dataclass(frozen=True)
class Snapshot:
    data: bytes  # the gzipped database
    raw_size: int  # bytes before compressing
    players: int
    made_at: datetime

    @property
    def size(self) -> int:
        return len(self.data)

    @property
    def part_count(self) -> int:
        return max(1, -(-self.size // MAX_UPLOAD))

    @property
    def fits(self) -> bool:
        return self.part_count <= MAX_PARTS

    def filename(self) -> str:
        return f"butterbot-{self.made_at:%Y-%m-%d-%H%M}.db.gz"

    def parts(self) -> list[tuple[str, bytes]]:
        """(filename, bytes) to upload: the whole file when it fits in one,
        otherwise MAX_UPLOAD-sized pieces named .001, .002, ... (joined back
        with `cat`, or opened as one by 7-Zip)."""
        if self.part_count == 1:
            return [(self.filename(), self.data)]
        return [
            (f"{self.filename()}.{i + 1:03}", self.data[start : start + MAX_UPLOAD])
            for i, start in enumerate(range(0, self.size, MAX_UPLOAD))
        ]


def size_text(size: int) -> str:
    if size < 1_000_000:
        return f"{size / 1000:.0f} KB"
    return f"{size / 1_000_000:.1f} MB"
