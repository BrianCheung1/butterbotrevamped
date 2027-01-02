"""The daily games' runs and scores (activity_scores, decision 0020)."""

import json
from dataclasses import dataclass

from butterbot.core.clock import to_db_time, utcnow
from butterbot.core.database import DatabaseManager


@dataclass(frozen=True)
class Saved:
    actions: list[str]
    score: int | None


@dataclass(frozen=True)
class Score:
    user_id: int
    name: str
    score: int  # a day's chips, or the week's total
    days: int  # days counted in it
    finished_at: str  # the last finish: earlier wins a tie


class ScoreRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def get(self, game: str, day: str, user_id: int) -> Saved | None:
        async with self._conn.execute(
            "SELECT detail, score FROM activity_scores "
            "WHERE game = ? AND day = ? AND user_id = ?",
            (game, day, user_id),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None
        detail = json.loads(row[0])
        return Saved(list(detail.get("actions", [])), row[1])

    async def save(
        self,
        game: str,
        day: str,
        user_id: int,
        name: str,
        actions: list[str],
        score: int | None,
    ) -> None:
        """Keep a run's moves; `score` once it's finished."""
        now = to_db_time(utcnow())
        async with self.db.transaction():
            await self._conn.execute(
                "INSERT INTO activity_scores "
                "(game, day, user_id, name, detail, score, started_at, finished_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(game, day, user_id) DO UPDATE SET "
                "name = excluded.name, detail = excluded.detail, "
                "score = excluded.score, finished_at = excluded.finished_at",
                (
                    game,
                    day,
                    user_id,
                    name,
                    json.dumps({"actions": actions}),
                    score,
                    now,
                    now if score is not None else None,
                ),
            )

    async def totals(self, game: str, first_day: str, last_day: str) -> list[Score]:
        """Every player's finished runs from first_day to last_day, added up,
        best first (the earlier finish first on a tie)."""
        async with self._conn.execute(
            "SELECT user_id, (SELECT n.name FROM activity_scores n "
            "WHERE n.game = s.game AND n.user_id = s.user_id "
            "ORDER BY n.day DESC LIMIT 1), "  # their newest name
            "SUM(score), COUNT(*), MAX(finished_at) "
            "FROM activity_scores s WHERE game = ? AND day BETWEEN ? AND ? "
            "AND score IS NOT NULL GROUP BY user_id "
            "ORDER BY SUM(score) DESC, MAX(finished_at)",
            (game, first_day, last_day),
        ) as cursor:
            rows = await cursor.fetchall()
        return [Score(*row) for row in rows]

    async def finished_days(self, game: str, user_id: int, limit: int) -> list[str]:
        """The days a player finished a run, newest first."""
        async with self._conn.execute(
            "SELECT day FROM activity_scores WHERE game = ? AND user_id = ? "
            "AND score IS NOT NULL ORDER BY day DESC LIMIT ?",
            (game, user_id, limit),
        ) as cursor:
            return [row[0] for row in await cursor.fetchall()]
