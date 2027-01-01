"""Schema changes schema.sql can't express (it only creates and drops tables).

Each step checks first, so running them on every start is safe.
"""

import re

import aiosqlite

# Columns no feature reads any more: games and settings (Steam, OSRS) that
# were removed, and heist betrayals.
UNUSED_COLUMNS = {
    # Early tries at bets (tested on the server only, never released) read
    # results from a Valorant game, then had Win / Lose on a player
    # (decision 0017); every bet is a question and its answers now.
    "bets": ["region", "match_id", "game_started_at", "puuid", "player"],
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
    # Worked out from the level (work.rules.next_level_xp), not stored.
    "user_work_stats": ["mining_next_level_xp", "fishing_next_level_xp"],
    # Never shown or set: the old bot always saved it empty.
    "movies": ["notes"],
}  # fmt: skip


# Columns added after a table was first created. CREATE TABLE IF NOT EXISTS
# leaves an existing table alone, so these are added here.
ADDED_COLUMNS = {
    "bets": {
        "question": "TEXT",
        "answers": "TEXT",
        "reposted": "INTEGER NOT NULL DEFAULT 0",
    },
    "users": {"best_daily_streak": "INTEGER NOT NULL DEFAULT 0"},
    "guild_settings": {
        "error_log_channel_id": "INTEGER",
        "crash_log_channel_id": "INTEGER",
        "backups_channel_id": "INTEGER",
        "servers_channel_id": "INTEGER",
        "mod_log_events": "TEXT",
        "leaderboard_events": "TEXT",
        "movie_board_channel_id": "INTEGER",
        "movie_board_message_id": "INTEGER",
    },
    "lottery_tickets": {"free_tickets": "INTEGER NOT NULL DEFAULT 0"},
    "lottery_draws": {"jackpot": "INTEGER NOT NULL DEFAULT 0"},
    "tft_players": {"shown_name": "TEXT", "shown_tag": "TEXT"},
    "valorant_players": {"puuid": "TEXT", "shown_name": "TEXT", "shown_tag": "TEXT"},
    "movies": {
        "year": "TEXT",
        "runtime": "TEXT",
        "genre": "TEXT",
        "director": "TEXT",
        "actors": "TEXT",
        "plot": "TEXT",
        "poster": "TEXT",
        "imdb_rating": "TEXT",
        "watched_at": "TIMESTAMP",
        "watched_by_id": "INTEGER",
        "watched_by_name": "TEXT",
        "added_note": "TEXT",
        "watching_at": "TIMESTAMP",
        "watching_by_name": "TEXT",
    },  # fmt: skip
    "movie_ratings": {"comment": "TEXT"},
}


# Columns created with the wrong type: discord ids stored as text.
RETYPED_COLUMNS = {
    "movies": {"guild_id": "INTEGER", "added_by_id": "INTEGER"},
}


# Time columns once saved as ISO text ('2026-01-01T12:00:00.123456'); every
# table now uses clock.to_db_time's '2026-01-01 12:00:00' (UTC).
ISO_TIME_COLUMNS = {
    "message_logs": ["created_at", "edited_at", "deleted_at"],
}

# Tables renamed. Runs before schema.sql, which would otherwise create the new
# name empty beside the old one.
RENAMED_TABLES = {"players": "valorant_players"}
# Slash commands renamed (old -> new qualified name), so /bot-stats keeps their
# all-time counts in command_usage instead of starting the new name from 0.
RENAMED_COMMANDS = {
    "movie board": "movies",
    "notifications": "settings notifications",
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


async def rename_tables(conn: aiosqlite.Connection) -> list[str]:
    """Rename RENAMED_TABLES still under their old name; returns 'old -> new'."""
    renamed = []
    for old, new in RENAMED_TABLES.items():
        if await columns(conn, old) and not await columns(conn, new):
            await conn.execute(f'ALTER TABLE "{old}" RENAME TO "{new}"')
            renamed.append(f"{old} -> {new}")
    await conn.commit()
    return renamed


async def rename_commands(conn: aiosqlite.Connection) -> list[str]:
    """Move RENAMED_COMMANDS' counts onto the new name, adding them to any the
    new name already has; returns 'old -> new'."""
    if not await columns(conn, "command_usage"):
        return []
    renamed = []
    for old, new in RENAMED_COMMANDS.items():
        cursor = await conn.execute(
            "SELECT uses, errors, last_used FROM command_usage WHERE name = ?", (old,)
        )
        if (row := await cursor.fetchone()) is None:
            continue
        await conn.execute(
            "INSERT INTO command_usage (name, uses, errors, last_used) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET "
            "uses = uses + excluded.uses, errors = errors + excluded.errors, "
            "last_used = CASE WHEN excluded.last_used > coalesce(last_used, '') "
            "THEN excluded.last_used ELSE last_used END",
            (new, *row),
        )
        await conn.execute("DELETE FROM command_usage WHERE name = ?", (old,))
        renamed.append(f"{old} -> {new}")
    await conn.commit()
    return renamed


async def convert_iso_times(conn: aiosqlite.Connection) -> int:
    """Rewrite ISO_TIME_COLUMNS values still in ISO form; returns how many."""
    converted = 0
    for table, names in ISO_TIME_COLUMNS.items():
        present = await columns(conn, table)
        for column in names:
            if column not in present:
                continue
            cursor = await conn.execute(
                f'UPDATE "{table}" SET "{column}" = '
                f"substr(replace(\"{column}\", 'T', ' '), 1, 19) "
                f"WHERE \"{column}\" LIKE '%T%'"
            )
            converted += cursor.rowcount
    await conn.commit()
    return converted
