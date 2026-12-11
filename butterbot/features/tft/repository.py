"""Saved TFT players (tft_players, names and tags lower-case), games (tft_games)
and the Community Dragon name map (tft_names)."""

import json

from butterbot.core.clock import to_db_time, utcnow
from butterbot.core.database import DatabaseManager, like


def _clean(name: str, tag: str) -> tuple[str, str]:
    return name.strip().lower(), tag.strip().lower()


class TftRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    # ---------------- Players ----------------

    async def save_player(
        self,
        name: str,
        tag: str,
        region: str,
        puuid: str,
        rank: str | None,
        lp: int | None,
        update_rank: bool = True,
    ) -> None:
        """Save a looked-up player. update_rank False: Riot didn't say their rank,
        so a saved one is kept."""
        rank_update = ", rank = excluded.rank, lp = excluded.lp" if update_rank else ""
        async with self.db.transaction():
            await self._conn.execute(
                "INSERT INTO tft_players "
                "(name, tag, region, puuid, rank, lp, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(name, tag) DO UPDATE SET region = excluded.region, "
                f"puuid = excluded.puuid, updated_at = excluded.updated_at{rank_update}",
                (*_clean(name, tag), region, puuid, rank, lp, to_db_time(utcnow())),
            )

    async def search_names(self, prefix: str, limit: int = 25) -> list[str]:
        async with self._conn.execute(
            "SELECT DISTINCT name FROM tft_players WHERE name LIKE ? ESCAPE '\\' "
            "ORDER BY name LIMIT ?",
            (like(prefix), limit),
        ) as cursor:
            return [r[0] for r in await cursor.fetchall()]

    async def search_tags(self, name: str, prefix: str, limit: int = 25) -> list[str]:
        async with self._conn.execute(
            "SELECT tag FROM tft_players WHERE name = ? AND tag LIKE ? ESCAPE '\\' "
            "ORDER BY tag LIMIT ?",
            (name.strip().lower(), like(prefix), limit),
        ) as cursor:
            return [r[0] for r in await cursor.fetchall()]

    # ---------------- Games ----------------

    async def save_games(self, games: list[dict]) -> None:
        if not games:
            return
        async with self.db.transaction():
            await self._conn.executemany(
                "INSERT OR REPLACE INTO tft_games (match_id, started_at, queue, data) "
                "VALUES (?, ?, ?, ?)",
                [
                    (g["id"], g["started_at"], g.get("queue"), json.dumps(g))
                    for g in games
                ],
            )

    async def games(self, ids: list[str]) -> dict[str, dict]:
        """The saved games among these ids, by id."""
        found: dict[str, dict] = {}
        ids = list(dict.fromkeys(ids))
        for start in range(0, len(ids), 500):  # SQLite's variable limit
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            async with self._conn.execute(
                f"SELECT match_id, data FROM tft_games WHERE match_id IN ({marks})",
                chunk,
            ) as cursor:
                found.update({r[0]: json.loads(r[1]) for r in await cursor.fetchall()})
        return found

    # ---------------- Names ----------------

    async def names(self) -> dict[str, str]:
        async with self._conn.execute("SELECT api_name, name FROM tft_names") as cursor:
            return {r[0]: r[1] for r in await cursor.fetchall()}

    async def replace_names(self, names: dict[str, str]) -> None:
        async with self.db.transaction():
            await self._conn.execute("DELETE FROM tft_names")
            await self._conn.executemany(
                "INSERT INTO tft_names (api_name, name) VALUES (?, ?)", names.items()
            )
