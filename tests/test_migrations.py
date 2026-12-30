"""Removing unused tables and columns, without losing anything in use."""

import pathlib
import sqlite3

import aiosqlite
import pytest

from butterbot.core.migrations import (
    UNUSED_COLUMNS,
    columns,
    convert_iso_times,
    drop_unused_columns,
    rename_commands,
    rename_tables,
)

SCHEMA = pathlib.Path(__file__).resolve().parents[1] / "database" / "schema.sql"


async def test_old_columns_are_dropped_and_data_kept(tmp_path):
    async with aiosqlite.connect(tmp_path / "old.db") as db:
        # An old database: the removed columns and tables still there.
        await db.executescript(
            """
            CREATE TABLE user_game_stats (
                user_id INTEGER PRIMARY KEY, rolls_played INTEGER DEFAULT 0,
                wordles_won INTEGER DEFAULT 0, wordles_lost INTEGER DEFAULT 0,
                wordles_played INTEGER DEFAULT 0, roulettes_won INTEGER DEFAULT 0,
                roulettes_lost INTEGER DEFAULT 0, roulettes_played INTEGER DEFAULT 0,
                roulettes_total_won INTEGER DEFAULT 0,
                roulettes_total_lost INTEGER DEFAULT 0, duel_stats TEXT DEFAULT '{}');
            CREATE TABLE guild_settings (
                guild_id INTEGER PRIMARY KEY, interest_channel_id INTEGER,
                steam_games_channel_id INTEGER, osrs_margin_channel_id INTEGER,
                osrs_below_avg_channel_id INTEGER);
            CREATE TABLE user_heist_stats (
                user_id INTEGER PRIMARY KEY, heists_joined INTEGER DEFAULT 0,
                backstabs INTEGER DEFAULT 0, times_betrayed INTEGER DEFAULT 0);
            CREATE TABLE user_buffs (user_id INTEGER, buff_type TEXT);
            CREATE TABLE bets (id INTEGER PRIMARY KEY, status TEXT, note TEXT,
                region TEXT NOT NULL, match_id TEXT, game_started_at TEXT,
                puuid TEXT NOT NULL, player TEXT NOT NULL);
            INSERT INTO user_heist_stats (user_id, heists_joined) VALUES (1, 4);
            CREATE TABLE user_work_stats (
                user_id INTEGER PRIMARY KEY, total_mining INTEGER DEFAULT 0,
                total_mining_value INTEGER DEFAULT 0, mining_level INTEGER DEFAULT 1,
                mining_xp INTEGER DEFAULT 0, mining_next_level_xp INTEGER DEFAULT 52,
                total_fishing INTEGER DEFAULT 0, total_fishing_value INTEGER DEFAULT 0,
                fishing_level INTEGER DEFAULT 1, fishing_xp INTEGER DEFAULT 0,
                fishing_next_level_xp INTEGER DEFAULT 52);
            INSERT INTO user_work_stats (user_id, mining_level, mining_xp)
                VALUES (1, 7, 4000);
            CREATE TABLE user_player_stats (user_id INTEGER PRIMARY KEY);
            CREATE TABLE steam_games (id INTEGER);
            CREATE TABLE movies (id INTEGER PRIMARY KEY, notes TEXT);
            INSERT INTO user_game_stats (user_id, rolls_played) VALUES (1, 17);
            INSERT INTO guild_settings (guild_id, interest_channel_id) VALUES (9, 55);
            """
        )
        await db.executescript(SCHEMA.read_text(encoding="utf-8"))
        dropped = await drop_unused_columns(db)
        assert len(dropped) == sum(len(c) for c in UNUSED_COLUMNS.values())
        assert await drop_unused_columns(db) == []  # safe on every start
        assert await columns(db, "user_game_stats") >= {"user_id", "rolls_played"}
        assert not await columns(db, "user_game_stats") & set(
            UNUSED_COLUMNS["user_game_stats"]
        )
        async with db.execute("SELECT rolls_played FROM user_game_stats") as cur:
            assert (await cur.fetchone())[0] == 17
        async with db.execute("SELECT * FROM user_heist_stats") as cur:
            assert (await cur.fetchone())[:2] == (1, 4)
        assert not await columns(db, "user_heist_stats") & {
            "backstabs",
            "times_betrayed",
        }
        async with db.execute("SELECT * FROM guild_settings") as cur:
            assert await cur.fetchall() == [(9, 55)]
        async with db.execute(
            "SELECT user_id, mining_level, mining_xp FROM user_work_stats"
        ) as cur:
            assert await cur.fetchall() == [(1, 7, 4000)]
        async with db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ) as cur:
            tables = {row[0] for row in await cur.fetchall()}
        assert "user_player_stats" not in tables and "steam_games" not in tables
        assert "user_buffs" not in tables
        assert "command_usage" in tables


async def test_a_fresh_database_has_nothing_to_drop(tmp_path):
    async with aiosqlite.connect(tmp_path / "new.db") as db:
        await db.executescript(SCHEMA.read_text(encoding="utf-8"))
        assert await drop_unused_columns(db) == []


async def test_movie_ids_become_integers_and_rows_keep(tmp_path):
    from butterbot.core.migrations import retype_columns

    async with aiosqlite.connect(tmp_path / "old.db") as db:
        await db.executescript(
            """
            CREATE TABLE movies (
                id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id TEXT NOT NULL,
                title TEXT NOT NULL, imdb_id TEXT NOT NULL, imdb_link TEXT,
                added_by_id TEXT NOT NULL, added_by_name TEXT NOT NULL,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, notes TEXT,
                UNIQUE (guild_id, imdb_id));
            INSERT INTO movies (guild_id, title, imdb_id, added_by_id, added_by_name)
            VALUES ('123', 'Alien', 'tt1', '77', 'bob');
            """
        )
        await db.executescript(SCHEMA.read_text(encoding="utf-8"))
        assert await retype_columns(db) == ["movies.guild_id", "movies.added_by_id"]
        assert await retype_columns(db) == []  # safe on every start
        async with db.execute(
            "SELECT typeof(guild_id), guild_id, added_by_id, title FROM movies"
        ) as cur:
            assert await cur.fetchall() == [("integer", 123, 77, "Alien")]
        with pytest.raises(sqlite3.IntegrityError):  # UNIQUE kept
            await db.execute(
                "INSERT INTO movies (guild_id, title, imdb_id, added_by_id, "
                "added_by_name) VALUES (123, 'Alien', 'tt1', 1, 'x')"
            )


async def test_indexes_that_repeat_a_primary_key_are_dropped(tmp_path):
    async with aiosqlite.connect(tmp_path / "old.db") as db:
        await db.executescript(
            "CREATE TABLE users (user_id INTEGER PRIMARY KEY, balance INTEGER);"
            "CREATE INDEX idx_users_user_id ON users(user_id);"
        )
        await db.executescript(SCHEMA.read_text(encoding="utf-8"))
        async with db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' AND name = ?",
            ("idx_users_user_id",),
        ) as cur:
            assert await cur.fetchone() is None


async def test_valorant_players_are_renamed_before_the_schema_runs(tmp_path):
    async with aiosqlite.connect(tmp_path / "old.db") as db:
        await db.executescript(
            "CREATE TABLE players (name TEXT, tag TEXT, rank TEXT, elo INTEGER, "
            "last_updated TIMESTAMP, PRIMARY KEY (name, tag));"
            "INSERT INTO players VALUES ('bob', 'na1', 'Gold 2', 1000, NULL);"
        )
        assert await rename_tables(db) == ["players -> valorant_players"]
        await db.executescript(SCHEMA.read_text(encoding="utf-8"))
        assert await rename_tables(db) == []  # nothing left to do
        assert not await columns(db, "players")
        async with db.execute("SELECT name, elo FROM valorant_players") as cursor:
            assert await cursor.fetchall() == [("bob", 1000)]


async def test_saved_message_times_move_to_the_shared_format(tmp_path):
    async with aiosqlite.connect(tmp_path / "old.db") as db:
        await db.executescript(SCHEMA.read_text(encoding="utf-8"))
        await db.executescript(
            "INSERT INTO message_logs (message_id, guild_id, channel_id, author_id, "
            "created_at, deleted_at) VALUES "
            "(1, 2, 3, 4, '2026-01-01T12:00:00.123456', '2026-01-02T08:30:00'),"
            "(2, 2, 3, 4, '2026-01-03 09:00:00', NULL);"
        )
        assert await convert_iso_times(db) == 2
        assert await convert_iso_times(db) == 0  # safe to run on every start
        async with db.execute(
            "SELECT created_at, deleted_at FROM message_logs ORDER BY message_id"
        ) as cursor:
            assert await cursor.fetchall() == [
                ("2026-01-01 12:00:00", "2026-01-02 08:30:00"),
                ("2026-01-03 09:00:00", None),
            ]


async def test_renamed_commands_keep_their_counts(tmp_path):
    """/movie board -> /movies: old uses join any the new name already has."""
    async with aiosqlite.connect(tmp_path / "t.db") as db:
        await db.executescript(SCHEMA.read_text())
        await db.executemany(
            "INSERT INTO command_usage VALUES (?, ?, ?, ?)",
            [
                ("movie board", 10, 1, "2026-12-29 10:00:00"),
                ("movies", 2, 0, "2026-12-30 09:00:00"),
                ("notifications", 4, 0, None),
                ("daily", 7, 0, "2026-12-30 08:00:00"),
            ],
        )
        assert await rename_commands(db) == [
            "movie board -> movies",
            "notifications -> settings notifications",
        ]
        rows = await (
            await db.execute("SELECT * FROM command_usage ORDER BY name")
        ).fetchall()
        assert rows == [
            ("daily", 7, 0, "2026-12-30 08:00:00"),
            ("movies", 12, 1, "2026-12-30 09:00:00"),
            ("settings notifications", 4, 0, None),
        ]
        assert await rename_commands(db) == []  # nothing left to move
