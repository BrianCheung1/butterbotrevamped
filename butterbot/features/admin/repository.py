"""All-time command use and database totals, for /bot-stats."""

import os
from dataclasses import dataclass, field
from datetime import timedelta

from butterbot.core.clock import to_db_time, utcnow
from butterbot.core.database import DatabaseManager


@dataclass
class UsageTotals:
    uses: int
    errors: int
    top: list[tuple[str, int, int]]  # (command, uses, errors), most used first


class CommandUsageRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def record_use(self, name: str) -> None:
        """A command starting (counted before it runs)."""
        async with self.db.transaction():
            await self.db.connection.execute(
                "INSERT INTO command_usage (name, uses, last_used) VALUES (?, 1, ?) "
                "ON CONFLICT(name) DO UPDATE SET uses = uses + 1, "
                "last_used = excluded.last_used",
                (name, to_db_time(utcnow())),
            )

    async def record_error(self, name: str) -> None:
        """A command that failed (its use was already counted)."""
        async with self.db.transaction():
            await self.db.connection.execute(
                "INSERT INTO command_usage (name, uses, errors) VALUES (?, 0, 1) "
                "ON CONFLICT(name) DO UPDATE SET errors = errors + 1",
                (name,),
            )

    async def totals(self, top: int = 10) -> UsageTotals:
        conn = self.db.connection
        async with conn.execute(
            "SELECT COALESCE(SUM(uses), 0), COALESCE(SUM(errors), 0) FROM command_usage"
        ) as cursor:
            uses, errors = await cursor.fetchone()
        async with conn.execute(
            "SELECT name, uses, errors FROM command_usage "
            "ORDER BY uses DESC, name LIMIT ?",
            (top,),
        ) as cursor:
            rows = [tuple(row) for row in await cursor.fetchall()]
        return UsageTotals(uses, errors, rows)


@dataclass
class DataStats:
    tables: dict[str, int] = field(default_factory=dict)
    file_size: int | None = None
    accounts: int = 0
    wallets: int = 0
    banks: int = 0
    games_played: dict[str, int] = field(default_factory=dict)
    heists: int = 0
    steals: int = 0
    stolen: int = 0
    mined: int = 0
    fished: int = 0
    valorant_players: int = 0
    valorant_games: int = 0
    movies: int = 0
    releases: int = 0  # CHANGELOG.md versions announced
    downtime: timedelta = timedelta()
    downtimes: int = 0


async def _value(conn, sql: str) -> int:
    try:
        async with conn.execute(sql) as cursor:
            row = await cursor.fetchone()
        return int(row[0] or 0) if row else 0
    except Exception:
        return 0


async def collect_data(conn, db_path: str | None) -> DataStats:
    stats = DataStats()
    async with conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ) as cursor:
        names = [row[0] for row in await cursor.fetchall()]
    for name in names:
        stats.tables[name] = await _value(conn, f'SELECT COUNT(*) FROM "{name}"')
    if db_path:
        stats.file_size = sum(
            os.path.getsize(p)
            for p in (db_path, f"{db_path}-wal", f"{db_path}-shm")
            if os.path.exists(p)
        )
    v = lambda sql: _value(conn, sql)  # noqa: E731
    stats.accounts = await v("SELECT COUNT(*) FROM users")
    stats.wallets = await v("SELECT SUM(balance) FROM users")
    stats.banks = await v("SELECT SUM(bank_balance) FROM user_bank_stats")
    for game in ("rolls", "blackjacks", "slots"):
        stats.games_played[game] = await v(
            f"SELECT SUM({game}_played) FROM user_game_stats"
        )
    stats.heists = await v("SELECT SUM(heists_joined) FROM user_heist_stats")
    stats.steals = await v("SELECT SUM(steals_attempted) FROM user_steal_stats")
    stats.stolen = await v("SELECT SUM(total_amount_stolen) FROM user_steal_stats")
    stats.mined = await v("SELECT SUM(total_mining) FROM user_work_stats")
    stats.fished = await v("SELECT SUM(total_fishing) FROM user_work_stats")
    stats.valorant_players = stats.tables.get("valorant_players", 0)
    stats.valorant_games = stats.tables.get("valorant_games", 0)
    stats.movies = stats.tables.get("movies", 0)
    stats.releases = stats.tables.get("patch_releases", 0)
    stats.downtimes = stats.tables.get("bot_downtime", 0)
    seconds = await v(
        "SELECT SUM(strftime('%s', ended_at) - strftime('%s', started_at)) "
        "FROM bot_downtime"
    )
    stats.downtime = timedelta(seconds=max(0, seconds))
    return stats
