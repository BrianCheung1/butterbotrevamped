"""Database backups posted to Discord: the snapshot itself and its limits,
with no Discord code."""

import gzip
import sqlite3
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


def pack(copy: sqlite3.Connection, made_at: datetime) -> Snapshot:
    """Check and compress `copy`, a finished backup of the database.
    Raises ValueError if the copy is damaged, so a bad file isn't kept."""
    status = copy.execute("PRAGMA integrity_check").fetchone()[0]
    if status != "ok":
        raise ValueError(f"The database copy failed its integrity check: {status}")
    players = copy.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    raw = copy.serialize()
    return Snapshot(gzip.compress(raw, mtime=0), len(raw), players, made_at)


def unpack(data: bytes) -> sqlite3.Connection:
    """Open a posted backup, for checking it or restoring from it."""
    conn = sqlite3.connect(":memory:")
    conn.deserialize(gzip.decompress(data))
    return conn


def size_text(size: int) -> str:
    if size < 1_000_000:
        return f"{size / 1000:.0f} KB"
    return f"{size / 1_000_000:.1f} MB"
