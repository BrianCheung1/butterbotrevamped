"""Saved Valorant players (the players table, names and tags lower-case) and
the live matches saved per player (valorant_matches, valorant_sync)."""

import json
from dataclasses import dataclass

from butterbot.core.database import DatabaseManager

UPSERT = (
    "INSERT INTO players (name, tag, rank, elo, last_updated) "
    "VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP) "
    "ON CONFLICT(name, tag) DO UPDATE SET rank = excluded.rank, "
    "elo = excluded.elo, last_updated = CURRENT_TIMESTAMP"
)
COLUMNS = "name, tag, rank, elo, last_updated"


def _clean(name: str, tag: str) -> tuple[str, str]:
    return name.strip().lower(), tag.strip().lower()


class PlayerRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def _rows(self, sql: str, params=()) -> list[dict]:
        async with self._conn.execute(sql, params) as cursor:
            names = [c[0] for c in cursor.description]
            return [dict(zip(names, row)) for row in await cursor.fetchall()]

    async def save(self, name: str, tag: str, rank: str, elo: int) -> None:
        await self.save_many([(name, tag, rank, elo)])

    async def save_many(self, players: list[tuple[str, str, str, int]]) -> None:
        if not players:
            return
        rows = [(*_clean(n, t), rank, elo) for n, t, rank, elo in players]
        async with self.db.transaction():
            await self._conn.executemany(UPSERT, rows)

    async def delete(self, name: str, tag: str) -> bool:
        return bool(await self.delete_many([(name, tag)]))

    async def delete_many(
        self, players: list[tuple[str, str]]
    ) -> list[tuple[str, str]]:
        """Delete players; returns the ones that existed."""
        removed = []
        async with self.db.transaction():
            for name, tag in players:
                cursor = await self._conn.execute(
                    "DELETE FROM players WHERE name = ? AND tag = ?", _clean(name, tag)
                )
                if cursor.rowcount:
                    removed.append(_clean(name, tag))
        return removed

    async def all(self) -> list[dict]:
        """Every player with a known rank."""
        return await self._rows(
            f"SELECT {COLUMNS} FROM players WHERE rank IS NOT NULL AND elo IS NOT NULL"
        )

    async def search_names(self, prefix: str, limit: int = 25) -> list[str]:
        rows = await self._rows(
            "SELECT DISTINCT name FROM players WHERE name LIKE ? ESCAPE '\\' "
            "ORDER BY name LIMIT ?",
            (_like(prefix), limit),
        )
        return [r["name"] for r in rows]

    async def search_tags(self, name: str, prefix: str, limit: int = 25) -> list[str]:
        rows = await self._rows(
            "SELECT tag FROM players WHERE name = ? AND tag LIKE ? ESCAPE '\\' "
            "ORDER BY tag LIMIT ?",
            (name.strip().lower(), _like(prefix), limit),
        )
        return [r["tag"] for r in rows]


@dataclass(frozen=True)
class SyncState:
    complete_from: str  # API timestamp; every match from here to the newest is saved
    reached_end: bool  # the history goes no further back


class MatchRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def ids(self, puuid: str) -> set[str]:
        async with self._conn.execute(
            "SELECT match_id FROM valorant_matches WHERE puuid = ?", (puuid,)
        ) as cursor:
            return {row[0] for row in await cursor.fetchall()}

    async def save(self, puuid: str, records: list[dict]) -> None:
        rows = [
            (
                puuid,
                r["meta"]["id"],
                r["meta"]["started_at"],
                (r["meta"].get("season") or {}).get("short"),
                json.dumps(r, separators=(",", ":")),
            )
            for r in records
        ]
        if not rows:
            return
        async with self.db.transaction():
            await self._conn.executemany(
                "INSERT OR REPLACE INTO valorant_matches "
                "(puuid, match_id, started_at, season, data) VALUES (?, ?, ?, ?, ?)",
                rows,
            )

    async def load(self, puuid: str) -> list[dict]:
        """Every saved match for the player, newest first."""
        async with self._conn.execute(
            "SELECT data FROM valorant_matches WHERE puuid = ? "
            "ORDER BY started_at DESC",
            (puuid,),
        ) as cursor:
            return [json.loads(row[0]) for row in await cursor.fetchall()]

    async def count_from(self, puuid: str, start: str) -> int:
        async with self._conn.execute(
            "SELECT COUNT(*) FROM valorant_matches WHERE puuid = ? AND started_at >= ?",
            (puuid, start),
        ) as cursor:
            return (await cursor.fetchone())[0]

    async def sync_state(self, puuid: str) -> SyncState | None:
        async with self._conn.execute(
            "SELECT complete_from, reached_end FROM valorant_sync WHERE puuid = ?",
            (puuid,),
        ) as cursor:
            row = await cursor.fetchone()
        return SyncState(row[0], bool(row[1])) if row else None

    async def set_sync(self, puuid: str, state: SyncState) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "INSERT INTO valorant_sync (puuid, complete_from, reached_end) "
                "VALUES (?, ?, ?) ON CONFLICT(puuid) DO UPDATE SET "
                "complete_from = excluded.complete_from, "
                "reached_end = excluded.reached_end",
                (puuid, state.complete_from, int(state.reached_end)),
            )


def _like(prefix: str) -> str:
    escaped = prefix.strip().lower().replace("\\", "\\\\")
    return escaped.replace("%", "\\%").replace("_", "\\_") + "%"
