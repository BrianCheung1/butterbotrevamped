"""Saved messages (the message_logs table)."""

import json
from datetime import UTC, datetime

from butterbot.core.database import DatabaseManager


def to_db_time(moment: datetime) -> str:
    """UTC ISO time without an offset, the format existing rows use."""
    return moment.astimezone(UTC).replace(tzinfo=None).isoformat()


class MessageLogRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def save(
        self,
        message_id: int,
        guild_id: int,
        channel_id: int,
        author_id: int,
        content: str | None,
        attachments: list[str],
        created_at: datetime,
    ) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "INSERT OR IGNORE INTO message_logs (message_id, guild_id, "
                "channel_id, author_id, content, attachments, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    message_id,
                    guild_id,
                    channel_id,
                    author_id,
                    content,
                    json.dumps(attachments),
                    to_db_time(created_at),
                ),
            )

    async def edited(
        self, message_id: int, before: str | None, after: str | None, at: datetime
    ) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "UPDATE message_logs SET content = ?, edited_before = ?, "
                "edited_after = ?, edited_at = ? WHERE message_id = ?",
                (after, before, after, to_db_time(at), message_id),
            )

    async def deleted(self, message_id: int, at: datetime) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "UPDATE message_logs SET deleted_at = ? WHERE message_id = ?",
                (to_db_time(at), message_id),
            )

    async def prune(self, before: datetime) -> int:
        """Forget messages sent before `before`; returns how many. Saved
        messages only serve delete and edit logs, so old ones aren't kept."""
        async with self.db.transaction():
            cursor = await self._conn.execute(
                "DELETE FROM message_logs WHERE created_at < ?", (to_db_time(before),)
            )
        return cursor.rowcount

    async def get(self, message_id: int) -> dict | None:
        async with self._conn.execute(
            "SELECT * FROM message_logs WHERE message_id = ?", (message_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row is None:
                return None
            return dict(zip([c[0] for c in cursor.description], row))
