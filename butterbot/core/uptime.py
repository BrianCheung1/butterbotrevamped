"""Tracks when the bot was offline, so offline time can be left out of timers.

While the bot runs it writes a heartbeat every few minutes. On startup, a gap
since the last heartbeat longer than GAP is saved as a downtime period.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from butterbot.core.clock import from_db_time, to_db_time, utcnow
from butterbot.core.database import DatabaseManager

Period = tuple[datetime, datetime]

# Heartbeats are written every 5 minutes; a longer gap means the bot was down.
HEARTBEAT_EVERY = timedelta(minutes=5)
GAP = timedelta(minutes=10)


@dataclass(frozen=True)
class LastRun:
    """How the previous run ended, read at startup."""

    last_seen: datetime | None  # last heartbeat, or the clean stop time
    clean: bool  # shut down on purpose (restart, update, /shutdown)


class Uptime:
    def __init__(
        self, db: DatabaseManager, clock: Callable[[], datetime] = utcnow
    ) -> None:
        self.db = db
        self.clock = clock
        self.last_run: LastRun | None = None  # set by record_startup

    async def record_startup(self) -> Period | None:
        """Save the offline period that just ended, if any, and beat."""
        now = self.clock()
        async with self.db.connection.execute(
            "SELECT last_seen FROM bot_heartbeat WHERE id = 1"
        ) as cursor:
            row = await cursor.fetchone()

        async with self.db.connection.execute(
            "SELECT stopped_at FROM bot_clean_stop WHERE id = 1"
        ) as cursor:
            stop = await cursor.fetchone()
        stopped_at = from_db_time(stop[0]) if stop else None
        if row is not None:
            self.last_run = LastRun(
                last_seen=stopped_at or from_db_time(row[0]), clean=stop is not None
            )

        if row is not None:
            went_down = from_db_time(row[0])
        else:
            # No heartbeat yet: this is the first start since uptime tracking
            # began. The bot was offline for a while before that, so count it
            # as down since the most recent daily claim.
            async with self.db.connection.execute(
                "SELECT MAX(last_daily_at) FROM users"
            ) as cursor:
                went_down = from_db_time((await cursor.fetchone())[0])

        period = None
        if went_down is not None and now - went_down > GAP:
            period = (went_down, now)
            async with self.db.transaction():
                await self.db.connection.execute(
                    "INSERT INTO bot_downtime (started_at, ended_at) VALUES (?, ?)",
                    (to_db_time(went_down), to_db_time(now)),
                )
        async with self.db.transaction():
            await self.db.connection.execute("DELETE FROM bot_clean_stop")
        await self.beat()
        return period

    async def beat(self) -> None:
        async with self.db.transaction():
            await self.db.connection.execute(
                """
                INSERT INTO bot_heartbeat (id, last_seen) VALUES (1, ?)
                ON CONFLICT(id) DO UPDATE SET last_seen = excluded.last_seen
                """,
                (to_db_time(self.clock()),),
            )

    async def record_stop(self) -> None:
        """Called on a clean shutdown, so the next start knows it wasn't a crash."""
        now = to_db_time(self.clock())
        async with self.db.transaction():
            await self.db.connection.execute(
                "INSERT OR REPLACE INTO bot_clean_stop (id, stopped_at) VALUES (1, ?)",
                (now,),
            )
            await self.db.connection.execute(
                "UPDATE bot_heartbeat SET last_seen = ? WHERE id = 1", (now,)
            )

    async def downtimes_since(self, since: datetime) -> list[Period]:
        async with self.db.connection.execute(
            "SELECT started_at, ended_at FROM bot_downtime WHERE ended_at > ?",
            (to_db_time(since),),
        ) as cursor:
            rows = await cursor.fetchall()
        return [(from_db_time(start), from_db_time(end)) for start, end in rows]
