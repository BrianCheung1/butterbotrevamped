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
        so a saved one is kept. A player is one puuid: rows under an old Riot ID
        (a renamed player) are dropped."""
        rank_update = ", rank = excluded.rank, lp = excluded.lp" if update_rank else ""
        key = _clean(name, tag)
        async with self.db.transaction():
            await self._conn.execute(
                "DELETE FROM tft_players WHERE puuid = ? AND NOT (name = ? AND tag = ?)",
                (puuid, *key),
            )
            await self._conn.execute(
                "INSERT INTO tft_players (name, tag, region, puuid, rank, lp, "
                "updated_at, shown_name, shown_tag) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(name, tag) DO UPDATE SET region = excluded.region, "
                "puuid = excluded.puuid, updated_at = excluded.updated_at, "
                f"shown_name = excluded.shown_name, shown_tag = excluded.shown_tag"
                f"{rank_update}",
                (
                    *key,
                    region,
                    puuid,
                    rank,
                    lp,
                    to_db_time(utcnow()),
                    name.strip(),
                    tag.strip(),
                ),
            )

    async def players(self) -> list[dict]:
        """Every saved player: name and tag as Riot writes them (lower-case if
        saved before that was kept), region, puuid, rank, lp, updated_at."""
        async with self._conn.execute(
            "SELECT coalesce(shown_name, name), coalesce(shown_tag, tag), region, "
            "puuid, rank, lp, updated_at, name, tag FROM tft_players"
        ) as cursor:
            keys = ("name", "tag", "region", "puuid", "rank", "lp", "updated_at")
            return [
                dict(zip(keys, r[:7], strict=True)) | {"key": (r[7], r[8])}
                for r in await cursor.fetchall()
            ]

    async def delete_players(
        self, keys: list[tuple[str, str]]
    ) -> list[tuple[str, str]]:
        """Take players off the leaderboard (their saved games stay); returns
        the (name, tag) keys that were there."""
        removed = []
        async with self.db.transaction():
            for name, tag in keys:
                cursor = await self._conn.execute(
                    "DELETE FROM tft_players WHERE name = ? AND tag = ?", (name, tag)
                )
                if cursor.rowcount:
                    removed.append((name, tag))
        return removed

    async def region_of(self, puuid: str) -> str | None:
        """The region a player was last saved with (None: not saved)."""
        async with self._conn.execute(
            "SELECT region FROM tft_players WHERE puuid = ?", (puuid,)
        ) as cursor:
            row = await cursor.fetchone()
        return row[0] if row else None

    async def save_ranks(
        self,
        ranks: list[tuple[tuple[str, str], str | None, int | None]],
        started: str,
    ) -> None:
        """New ranks from the refresh job: ((name, tag) key, rank, lp). A player
        saved by a lookup since the job started (`started`) keeps that newer rank."""
        if not ranks:
            return
        now = to_db_time(utcnow())
        async with self.db.transaction():
            await self._conn.executemany(
                "UPDATE tft_players SET rank = ?, lp = ?, updated_at = ? "
                "WHERE name = ? AND tag = ? AND updated_at <= ?",
                [(rank, lp, now, *key, started) for key, rank, lp in ranks],
            )

    async def search_names(self, prefix: str, limit: int = 25) -> list[str]:
        async with self._conn.execute(
            "SELECT DISTINCT coalesce(shown_name, name) FROM tft_players "
            "WHERE name LIKE ? ESCAPE '\\' ORDER BY name LIMIT ?",
            (like(prefix), limit),
        ) as cursor:
            return [r[0] for r in await cursor.fetchall()]

    async def search_tags(self, name: str, prefix: str, limit: int = 25) -> list[str]:
        async with self._conn.execute(
            "SELECT coalesce(shown_tag, tag) FROM tft_players "
            "WHERE name = ? AND tag LIKE ? ESCAPE '\\' ORDER BY tag LIMIT ?",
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
