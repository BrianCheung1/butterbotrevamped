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

from butterbot.features.backups.rules import LARGEST, Snapshot

# What a backup counts, so the post shows what's in it and a sharp drop from
# the last one stands out: (key, SQL giving one number). A table a database
# doesn't have yet counts as nothing.
COUNTS = (
    ("players", "SELECT COUNT(*) FROM users"),
    ("servers", "SELECT COUNT(*) FROM guild_settings"),
    ("money", "SELECT (SELECT COALESCE(SUM(balance), 0) FROM users)"
              " + (SELECT COALESCE(SUM(bank_balance), 0) FROM user_bank_stats)"),
    ("valorant_players", "SELECT COUNT(*) FROM valorant_players"),
    ("valorant_games", "SELECT COUNT(*) FROM valorant_games"),
    ("tft_players", "SELECT COUNT(*) FROM tft_players"),
    ("tft_games", "SELECT COUNT(*) FROM tft_games"),
    ("movies", "SELECT COUNT(*) FROM movies"),
    ("bets", "SELECT COUNT(*) FROM bets"),
    ("lottery_tickets", "SELECT COUNT(*) FROM lottery_tickets"),
    ("ledger", "SELECT COUNT(*) FROM money_ledger"),
)  # fmt: skip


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
    counts = {}
    for key, sql in COUNTS:
        try:
            counts[key] = copy.execute(sql).fetchone()[0] or 0
        except sqlite3.OperationalError:  # a table this database doesn't have
            pass
    packed = io.BytesIO()
    with (
        path.open("rb") as raw,
        gzip.GzipFile(filename="", mode="wb", fileobj=packed, mtime=0) as out,
    ):
        shutil.copyfileobj(raw, out, 1024 * 1024)
    return Snapshot(
        packed.getvalue(), path.stat().st_size, made_at, counts, largest(copy)
    )


def largest(copy: sqlite3.Connection) -> list[tuple[str, int]]:
    """The biggest tables (indexes left out) and their bytes on disk; empty
    where SQLite was built without dbstat."""
    try:
        return copy.execute(
            "SELECT d.name, SUM(d.pgsize) AS size FROM dbstat d "
            "JOIN sqlite_master m ON m.name = d.name AND m.type = 'table' "
            "GROUP BY d.name ORDER BY size DESC LIMIT ?",
            (LARGEST,),
        ).fetchall()
    except sqlite3.OperationalError:
        return []


def unpack(data: bytes) -> sqlite3.Connection:
    """Open a posted backup, for checking it or restoring from it."""
    conn = sqlite3.connect(":memory:")
    conn.deserialize(gzip.decompress(data))
    return conn
