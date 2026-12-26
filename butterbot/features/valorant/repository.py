"""Saved Valorant players (the valorant_players table, names and tags lower-case) and
the live matches saved per player (valorant_matches, valorant_sync)."""

import json
from dataclasses import dataclass
from datetime import datetime

from butterbot.core.database import DatabaseManager, like
from butterbot.features.valorant import rounds

UPSERT = (
    "INSERT INTO valorant_players (name, tag, rank, elo, last_updated, puuid, "
    "shown_name, shown_tag) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, ?, ?, ?) "
    "ON CONFLICT(name, tag) DO UPDATE SET rank = excluded.rank, "
    "elo = excluded.elo, last_updated = CURRENT_TIMESTAMP, "
    "puuid = coalesce(excluded.puuid, valorant_players.puuid), "
    "shown_name = excluded.shown_name, shown_tag = excluded.shown_tag"
)
# A player is one account: a row under an old Riot ID (they renamed) goes.
DROP_OLD_NAME = (
    "DELETE FROM valorant_players WHERE puuid = ? AND NOT (name = ? AND tag = ?)"
)
# Names as Riot writes them ("HeyGMoney"); the key columns stay lower-case.
COLUMNS = (
    "coalesce(shown_name, name) AS name, coalesce(shown_tag, tag) AS tag, "
    "rank, elo, last_updated, puuid"
)
# A saved game older than the version given as the parameter, that HenrikDev
# hasn't already failed to serve again.
OUTDATED = (
    "coalesce(json_extract(data, '$.v'), 0) < ? "
    "AND json_extract(data, '$.refetch_failed') IS NULL"
)


def _json(value) -> str:
    return json.dumps(value, separators=(",", ":"))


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

    async def save(
        self, name: str, tag: str, rank: str, elo: int, puuid: str | None = None
    ) -> None:
        await self.save_many([(name, tag, rank, elo, puuid)])

    async def save_many(
        self, players: list[tuple[str, str, str, int, str | None]]
    ) -> None:
        """Save players (name, tag, rank, elo, puuid), the name as given for
        showing (callers pass Riot's own spelling). An unknown puuid (None)
        keeps the saved one."""
        if not players:
            return
        rows = [
            (*_clean(n, t), rank, elo, puuid, n.strip(), t.strip())
            for n, t, rank, elo, puuid in players
        ]
        async with self.db.transaction():
            for name, tag, _, _, puuid, *_ in rows:
                if puuid:
                    await self._conn.execute(DROP_OLD_NAME, (puuid, name, tag))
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
                    "DELETE FROM valorant_players WHERE name = ? AND tag = ?",
                    _clean(name, tag),
                )
                if cursor.rowcount:
                    removed.append(_clean(name, tag))
        return removed

    async def all(self) -> list[dict]:
        """Every player with a known rank."""
        return await self._rows(
            f"SELECT {COLUMNS} FROM valorant_players WHERE rank IS NOT NULL AND elo IS NOT NULL"
        )

    async def tracked(self) -> list[dict]:
        """Every player whose games the bot can find (a known puuid), ranked
        or not: name, tag (as Riot writes them) and puuid."""
        return await self._rows(
            "SELECT coalesce(shown_name, name) AS name, coalesce(shown_tag, tag) AS tag, "
            "puuid FROM valorant_players WHERE puuid IS NOT NULL"
        )

    async def search_names(self, prefix: str, limit: int = 25) -> list[str]:
        rows = await self._rows(
            "SELECT DISTINCT coalesce(shown_name, name) AS name FROM valorant_players "
            "WHERE name LIKE ? ESCAPE '\\' ORDER BY name LIMIT ?",
            (like(prefix.lower()), limit),
        )
        return [r["name"] for r in rows]

    async def search_tags(self, name: str, prefix: str, limit: int = 25) -> list[str]:
        rows = await self._rows(
            "SELECT coalesce(shown_tag, tag) AS tag FROM valorant_players "
            "WHERE name = ? AND tag LIKE ? ESCAPE '\\' ORDER BY tag LIMIT ?",
            (name.strip().lower(), like(prefix), limit),
        )
        return [r["tag"] for r in rows]


@dataclass(frozen=True)
class SyncState:
    complete_from: str  # every match from here to the newest is listed
    list_end: bool  # Riot's match list goes no further back
    deep_end: bool = False  # nor do HenrikDev's pages


class GameRepository:
    """Saved games (shared by everyone in them) and each player's match list."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    # ---------------- Games ----------------

    async def save_games(self, games: list[dict]) -> None:
        """Save games; each one's round log ("r") goes in valorant_rounds."""
        rows, logs = [], []
        for g in games:
            game = {k: v for k, v in g.items() if k != "r"}
            rows.append(
                (g["id"], g["started_at"], g.get("season"), _json(game))
            )  # fmt: skip
            if g.get("r") is not None:
                logs.append((g["id"], _json(g["r"])))
        if not rows:
            return
        async with self.db.transaction():
            await self._conn.executemany(
                "INSERT OR REPLACE INTO valorant_games "
                "(match_id, started_at, season, data) VALUES (?, ?, ?, ?)",
                rows,
            )
            await self._conn.executemany(
                "INSERT OR REPLACE INTO valorant_rounds (match_id, data) VALUES (?, ?)",
                logs,
            )

    async def raw_games(self, ids: list[str]) -> dict[str, tuple[str, str | None]]:
        """These saved games as JSON text, with their round logs (None when
        a game has none), by match id: left for the caller to read off the
        event loop, a few at a time (a whole history read at once takes
        hundreds of MB)."""
        out: dict[str, tuple[str, str | None]] = {}
        ids = list(dict.fromkeys(ids))
        for start in range(0, len(ids), 500):  # SQLite variable limit
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            async with self._conn.execute(
                "SELECT g.match_id, g.data, r.data FROM valorant_games g "
                "LEFT JOIN valorant_rounds r USING (match_id) "
                f"WHERE g.match_id IN ({marks})",
                chunk,
            ) as cursor:
                for match_id, game, log in await cursor.fetchall():
                    out[match_id] = (game, log)
        return out

    async def game_ids(self) -> set[str]:
        """Every saved game."""
        async with self._conn.execute("SELECT match_id FROM valorant_games") as cursor:
            return {r[0] for r in await cursor.fetchall()}

    async def game_texts(self, ids: list[str]) -> list[str]:
        """These saved games as JSON text (no round logs), left for the caller
        to read off the event loop."""
        out: list[str] = []
        for start in range(0, len(ids), 500):  # SQLite variable limit
            chunk = ids[start : start + 500]
            async with self._conn.execute(
                "SELECT data FROM valorant_games "
                f"WHERE match_id IN ({','.join('?' * len(chunk))})",
                chunk,
            ) as cursor:
                out += [r[0] for r in await cursor.fetchall()]
        return out

    async def logged_ids(self) -> set[str]:
        """The saved games that have a round log."""
        async with self._conn.execute(
            "SELECT match_id FROM valorant_games JOIN valorant_rounds USING (match_id)"
        ) as cursor:
            return {row[0] for row in await cursor.fetchall()}

    async def logged_games(
        self, ids: list[str]
    ) -> list[tuple[str, str | None, str, str, str]]:
        """These saved games with their round logs, as (match id, act, start
        time, the game's JSON, the log's JSON), left for the caller to read
        off the event loop."""
        out: list[tuple[str, str | None, str, str, str]] = []
        for start in range(0, len(ids), 500):  # SQLite variable limit
            chunk = ids[start : start + 500]
            async with self._conn.execute(
                "SELECT g.match_id, g.season, g.started_at, g.data, r.data "
                "FROM valorant_games g "
                "JOIN valorant_rounds r USING (match_id) "
                f"WHERE g.match_id IN ({','.join('?' * len(chunk))})",
                chunk,
            ) as cursor:
                out += await cursor.fetchall()
        return out

    async def games(self, ids: list[str]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        ids = list(dict.fromkeys(ids))
        for start in range(0, len(ids), 500):  # SQLite variable limit
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            async with self._conn.execute(
                f"SELECT match_id, data FROM valorant_games WHERE match_id IN ({marks})",
                chunk,
            ) as cursor:
                for match_id, data in await cursor.fetchall():
                    out[match_id] = json.loads(data)
        return out

    async def outdated(self, limit: int) -> list[str]:
        """Saved games from before the current version (rounds.GAME_VERSION),
        newest first, leaving out ones HenrikDev couldn't serve again."""
        async with self._conn.execute(
            f"SELECT match_id FROM valorant_games WHERE {OUTDATED} "
            "ORDER BY started_at DESC LIMIT ?",
            (rounds.GAME_VERSION, limit),
        ) as cursor:
            return [r[0] for r in await cursor.fetchall()]

    async def refetch_counts(self) -> tuple[int, int]:
        """(Saved games still waiting to be downloaded again, all saved games)."""
        async with self._conn.execute(
            f"SELECT count(*) FILTER (WHERE {OUTDATED}), count(*) FROM valorant_games",
            (rounds.GAME_VERSION,),
        ) as cursor:
            waiting, total = await cursor.fetchone()
        return waiting, total

    async def mark_refetch_failed(self, ids: list[str]) -> None:
        """Keep these games as they are and stop asking for them again."""
        if not ids:
            return
        async with self.db.transaction():
            await self._conn.executemany(
                "UPDATE valorant_games SET data = "
                "json_set(data, '$.refetch_failed', 1) WHERE match_id = ?",
                [(i,) for i in ids],
            )

    async def latest_season(self) -> str | None:
        """The act of the newest game anyone has saved: the act running now,
        as far as the bot knows."""
        async with self._conn.execute(
            "SELECT season FROM valorant_games WHERE season IS NOT NULL "
            "ORDER BY started_at DESC LIMIT 1"
        ) as cursor:
            row = await cursor.fetchone()
        return row[0] if row else None

    async def seasons(self, ids: list[str]) -> dict[str, str | None]:
        """Which of these games are saved, with each one's act."""
        found: dict[str, str | None] = {}
        ids = list(dict.fromkeys(ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            async with self._conn.execute(
                "SELECT match_id, season FROM valorant_games "
                f"WHERE match_id IN ({marks})",
                chunk,
            ) as cursor:
                found.update({r[0]: r[1] for r in await cursor.fetchall()})
        return found

    # ---------------- Match lists ----------------

    async def unsaved(self, puuids: list[str]) -> int:
        """Games on these players' match lists that aren't saved yet (each
        counted once)."""
        if not puuids:
            return 0
        marks = ",".join("?" * len(puuids))
        async with self._conn.execute(
            "SELECT COUNT(DISTINCT h.match_id) FROM valorant_history h "
            "LEFT JOIN valorant_games g USING (match_id) "
            f"WHERE g.match_id IS NULL AND h.puuid IN ({marks})",
            puuids,
        ) as cursor:
            return (await cursor.fetchone())[0]

    async def add_history(self, puuid: str, rows: list[tuple[str, str]]) -> None:
        if not rows:
            return
        async with self.db.transaction():
            await self._conn.executemany(
                "INSERT OR IGNORE INTO valorant_history (puuid, match_id, started_at) "
                "VALUES (?, ?, ?)",
                [(puuid, match_id, started) for match_id, started in rows],
            )

    async def history(self, puuid: str, since: str = "") -> list[tuple[str, str]]:
        """(match id, start time), newest first, from `since` on."""
        async with self._conn.execute(
            "SELECT match_id, started_at FROM valorant_history "
            "WHERE puuid = ? AND started_at >= ? ORDER BY started_at DESC",
            (puuid, since),
        ) as cursor:
            return [(r[0], r[1]) for r in await cursor.fetchall()]

    async def sync_state(self, puuid: str) -> SyncState | None:
        async with self._conn.execute(
            "SELECT complete_from, list_end, deep_end FROM valorant_history_sync "
            "WHERE puuid = ?",
            (puuid,),
        ) as cursor:
            row = await cursor.fetchone()
        return SyncState(row[0], bool(row[1]), bool(row[2])) if row else None

    async def set_sync(self, puuid: str, state: SyncState) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "INSERT INTO valorant_history_sync "
                "(puuid, complete_from, list_end, deep_end) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(puuid) DO UPDATE SET "
                "complete_from = excluded.complete_from, "
                "list_end = excluded.list_end, deep_end = excluded.deep_end",
                (puuid, state.complete_from, int(state.list_end), int(state.deep_end)),
            )


@dataclass
class LoadingMessage:
    message_id: int
    channel_id: int | None
    token: str
    owner_id: int
    name: str
    tag: str
    region: str
    period: str
    started_at: datetime


class LoadingRepository:
    """/valorant stats messages still loading in the background."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def add(self, m: LoadingMessage) -> None:
        async with self.db.transaction():
            await self.db.connection.execute(
                "INSERT OR REPLACE INTO valorant_loading (message_id, channel_id, "
                "token, owner_id, name, tag, region, period, started_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (m.message_id, m.channel_id, m.token, m.owner_id, m.name, m.tag,
                 m.region, m.period, m.started_at.isoformat()),
            )  # fmt: skip

    async def remove(self, message_id: int) -> None:
        async with self.db.transaction():
            await self.db.connection.execute(
                "DELETE FROM valorant_loading WHERE message_id = ?", (message_id,)
            )

    async def all(self) -> list[LoadingMessage]:
        async with self.db.connection.execute(
            "SELECT message_id, channel_id, token, owner_id, name, tag, region, "
            "period, started_at FROM valorant_loading"
        ) as cursor:
            rows = await cursor.fetchall()
        return [
            LoadingMessage(*row[:8], datetime.fromisoformat(row[8])) for row in rows
        ]
