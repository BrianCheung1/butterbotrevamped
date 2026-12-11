"""Database backups posted to Discord: what a snapshot is and its limits.
No Discord, no database."""

from dataclasses import dataclass
from datetime import datetime

# Discord's upload limit without server boosts is 10 MB; leave room for the
# message around the file.
MAX_UPLOAD = 9_500_000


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
    def fits(self) -> bool:
        return self.size <= MAX_UPLOAD

    def filename(self) -> str:
        return f"butterbot-{self.made_at:%Y-%m-%d-%H%M}.db.gz"


def size_text(size: int) -> str:
    if size < 1_000_000:
        return f"{size / 1000:.0f} KB"
    return f"{size / 1_000_000:.1f} MB"
