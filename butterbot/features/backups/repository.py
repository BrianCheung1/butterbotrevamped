"""Copying the live database into a checked, gzipped snapshot, and opening one."""

import asyncio
import gzip
import sqlite3
from datetime import datetime

import aiosqlite

from butterbot.features.backups.rules import Snapshot


async def snapshot(conn: aiosqlite.Connection, now: datetime) -> Snapshot:
    """A consistent, checked, gzipped copy of the live database."""
    copy = sqlite3.connect(":memory:", check_same_thread=False)
    try:
        await conn.backup(copy)  # safe while the bot keeps writing
        return await asyncio.to_thread(pack, copy, now)
    finally:
        copy.close()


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
