"""Copying the live database into a checked, gzipped snapshot, and opening one."""

import asyncio
import gzip
import io
import shutil
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

import aiosqlite

from butterbot.features.backups.rules import Snapshot


async def snapshot(conn: aiosqlite.Connection, now: datetime) -> Snapshot:
    """A consistent, checked, gzipped copy of the live database. The copy is
    a temporary file, gzipped from disk a piece at a time: copying the whole
    database into memory (250 MB, twice) pushed the 1 GB server into swap."""
    with tempfile.TemporaryDirectory(prefix="butterbot-backup-") as folder:
        path = Path(folder) / "copy.db"
        copy = sqlite3.connect(path, check_same_thread=False)
        try:
            await conn.backup(copy)  # safe while the bot keeps writing
            return await asyncio.to_thread(pack, copy, now, path)
        finally:
            copy.close()


def pack(copy: sqlite3.Connection, made_at: datetime, path: Path) -> Snapshot:
    """Check `copy`, a finished backup of the database saved at `path`, and
    gzip that file. Raises ValueError if the copy is damaged, so a bad file
    isn't kept."""
    copy.execute("PRAGMA journal_mode=DELETE")  # all of it in the one file
    status = copy.execute("PRAGMA integrity_check").fetchone()[0]
    if status != "ok":
        raise ValueError(f"The database copy failed its integrity check: {status}")
    players = copy.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    packed = io.BytesIO()
    with (
        path.open("rb") as raw,
        gzip.GzipFile(filename="", mode="wb", fileobj=packed, mtime=0) as out,
    ):
        shutil.copyfileobj(raw, out, 1024 * 1024)
    return Snapshot(packed.getvalue(), path.stat().st_size, players, made_at)


def unpack(data: bytes) -> sqlite3.Connection:
    """Open a posted backup, for checking it or restoring from it."""
    conn = sqlite3.connect(":memory:")
    conn.deserialize(gzip.decompress(data))
    return conn
