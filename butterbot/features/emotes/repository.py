"""Emoji requests waiting for a moderator (emote_requests, decision 0016)."""

from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import from_db_time, to_db_time
from butterbot.core.database import DatabaseManager


@dataclass(frozen=True)
class Request:
    message_id: int
    channel_id: int
    guild_id: int
    requester_id: int
    name: str
    expires: datetime


class EmoteRequestRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def add(self, request: Request) -> None:
        async with self.db.transaction():
            await self.db.connection.execute(
                "INSERT OR REPLACE INTO emote_requests (message_id, channel_id, "
                "guild_id, requester_id, name, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    request.message_id,
                    request.channel_id,
                    request.guild_id,
                    request.requester_id,
                    request.name,
                    to_db_time(request.expires),
                ),
            )

    async def take(self, message_id: int) -> Request | None:
        """The request on this message, removed: it's being answered or
        expired. None once it's gone, so it's only answered once."""
        async with self.db.transaction():
            async with self.db.connection.execute(
                "SELECT message_id, channel_id, guild_id, requester_id, name, "
                "expires_at FROM emote_requests WHERE message_id = ?",
                (message_id,),
            ) as cursor:
                row = await cursor.fetchone()
            if row is None:
                return None
            await self.db.connection.execute(
                "DELETE FROM emote_requests WHERE message_id = ?", (message_id,)
            )
        return Request(*row[:5], from_db_time(row[5]))

    async def expired(self, now: datetime) -> list[int]:
        """The messages of requests past their time."""
        async with self.db.connection.execute(
            "SELECT message_id FROM emote_requests WHERE expires_at <= ?",
            (to_db_time(now),),
        ) as cursor:
            return [row[0] for row in await cursor.fetchall()]
