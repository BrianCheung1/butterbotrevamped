"""Schema changes schema.sql can't express (it only creates and drops tables).

Each step checks first, so running them on every start is safe.
"""

import re

import aiosqlite

# Columns no feature reads any more: games and settings (Steam, OSRS) that
# were removed, and heist betrayals.
UNUSED_COLUMNS = {
    "user_game_stats": [
        "wordles_won", "wordles_lost", "wordles_played",
        "roulettes_won", "roulettes_lost", "roulettes_played",
        "roulettes_total_won", "roulettes_total_lost", "duel_stats",
    ],
    "guild_settings": [
        "steam_games_channel_id",
        "osrs_margin_channel_id",
        "osrs_below_avg_channel_id",
    ],
    "user_heist_stats": ["backstabs", "times_betrayed"],
}  # fmt: skip


# Columns added after a table was first created. CREATE TABLE IF NOT EXISTS
# leaves an existing table alone, so these are added here.
ADDED_COLUMNS = {
    "guild_settings": {
        "error_log_channel_id": "INTEGER",
        "crash_log_channel_id": "INTEGER",
        "backups_channel_id": "INTEGER",
    },
    "lottery_tickets": {"free_tickets": "INTEGER NOT NULL DEFAULT 0"},
    "lottery_draws": {"jackpot": "INTEGER NOT NULL DEFAULT 0"},
}


# Columns created with the wrong type: discord ids stored as text.
RETYPED_COLUMNS = {
    "movies": {"guild_id": "INTEGER", "added_by_id": "INTEGER"},
}


async def columns(conn: aiosqlite.Connection, table: str) -> set[str]:
    async with conn.execute(f'PRAGMA table_info("{table}")') as cursor:
        return {row[1] for row in await cursor.fetchall()}


async def drop_unused_columns(conn: aiosqlite.Connection) -> list[str]:
    """Drop the UNUSED_COLUMNS that still exist; returns 'table.column' dropped."""
    dropped = []
    for table, unused in UNUSED_COLUMNS.items():
        present = await columns(conn, table)
        for column in unused:
            if column in present:
                await conn.execute(f'ALTER TABLE "{table}" DROP COLUMN "{column}"')
                dropped.append(f"{table}.{column}")
    await conn.commit()
    return dropped


async def add_missing_columns(conn: aiosqlite.Connection) -> list[str]:
    """Add the ADDED_COLUMNS that don't exist yet; returns 'table.column' added."""
    added = []
    for table, wanted in ADDED_COLUMNS.items():
        present = await columns(conn, table)
        if not present:
            continue  # no such table yet: schema.sql creates it with the column
        for column, kind in wanted.items():
            if column not in present:
                await conn.execute(
                    f'ALTER TABLE "{table}" ADD COLUMN "{column}" {kind}'
                )
                added.append(f"{table}.{column}")
    await conn.commit()
    return added


async def retype_columns(conn: aiosqlite.Connection) -> list[str]:
    """Give RETYPED_COLUMNS their new type; returns 'table.column' changed.

    SQLite can't change a column's type, so the table is rebuilt from its own
    CREATE statement with the types swapped (keeping its constraints), and the
    rows are copied across converted.
    """
    changed = []
    for table, wanted in RETYPED_COLUMNS.items():
        async with conn.execute(f'PRAGMA table_info("{table}")') as cursor:
            info = {row[1]: row[2].upper() for row in await cursor.fetchall()}
        wrong = {c: t for c, t in wanted.items() if c in info and info[c] != t}
        if not wrong:
            continue
        async with conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ) as cursor:
            create = (await cursor.fetchone())[0]
        for column, kind in wrong.items():
            create = re.sub(
                rf'(\b"?{column}"?\s+)\w+', rf"\g<1>{kind}", create, count=1
            )
        create = re.sub(
            rf'CREATE TABLE\s+(IF NOT EXISTS\s+)?"?{table}"?',
            f'CREATE TABLE "{table}__retyped"',
            create,
            count=1,
        )
        names = list(info)
        select = ", ".join(
            f'CAST("{c}" AS {wrong[c]})' if c in wrong else f'"{c}"' for c in names
        )
        quoted = ", ".join(f'"{c}"' for c in names)
        await conn.execute("BEGIN")
        await conn.execute(create)
        await conn.execute(
            f'INSERT INTO "{table}__retyped" ({quoted}) SELECT {select} FROM "{table}"'
        )
        await conn.execute(f'DROP TABLE "{table}"')
        await conn.execute(f'ALTER TABLE "{table}__retyped" RENAME TO "{table}"')
        await conn.commit()
        changed += [f"{table}.{c}" for c in wrong]
    return changed
