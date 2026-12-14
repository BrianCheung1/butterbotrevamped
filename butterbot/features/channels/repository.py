"""Which channel each server uses for each purpose (the guild_settings table)."""

from butterbot.core.database import DatabaseManager
from butterbot.features.channels.rules import TYPES, channel_type


class GuildSettingsRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def get(self, guild_id: int, key: str) -> int | None:
        column = channel_type(key).key  # only known columns reach the SQL
        async with self._conn.execute(
            f"SELECT {column} FROM guild_settings WHERE guild_id = ?", (guild_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return row[0] if row else None

    async def _row(self, guild_id: int) -> dict:
        """The server's guild_settings row by column name; {} if it has none."""
        async with self._conn.execute(
            "SELECT * FROM guild_settings WHERE guild_id = ?", (guild_id,)
        ) as cursor:
            row = await cursor.fetchone()
            names = [d[0] for d in cursor.description] if row else []
        return dict(zip(names, row)) if row else {}

    async def all(self, guild_id: int) -> dict[str, int | None]:
        """Every known channel type for the server, None where unset."""
        saved = await self._row(guild_id)
        return {t.key: saved.get(t.key) for t in TYPES}

    async def panel(
        self, guild_id: int
    ) -> tuple[dict[str, int | None], dict[str, str | None]]:
        """Every channel type (as `all`) and each type's saved events text, by
        type key, in one read."""
        saved = await self._row(guild_id)
        settings = {t.key: saved.get(t.key) for t in TYPES}
        events = {t.key: saved.get(t.events_column) for t in TYPES if t.events_column}
        return settings, events

    async def events(self, guild_id: int, key: str) -> str | None:
        """A type's saved events text (None: every event)."""
        column = _events_column(key)
        async with self._conn.execute(
            f"SELECT {column} FROM guild_settings WHERE guild_id = ?", (guild_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return row[0] if row else None

    async def set(self, guild_id: int, key: str, channel_id: int) -> None:
        column = channel_type(key).key
        async with self.db.transaction():
            await self._conn.execute(
                f"INSERT INTO guild_settings (guild_id, {column}) VALUES (?, ?) "
                f"ON CONFLICT(guild_id) DO UPDATE SET {column} = excluded.{column}",
                (guild_id, channel_id),
            )

    async def remove(self, guild_id: int, key: str) -> bool:
        """Unset a channel. False if it wasn't set."""
        column = channel_type(key).key
        async with self.db.transaction():
            cursor = await self._conn.execute(
                f"UPDATE guild_settings SET {column} = NULL "
                f"WHERE guild_id = ? AND {column} IS NOT NULL",
                (guild_id,),
            )
        return cursor.rowcount > 0

    async def mod_log(self, guild_id: int) -> tuple[int | None, str | None]:
        """The server's mod log channel and its saved events (None: all)."""
        async with self._conn.execute(
            "SELECT mod_log_channel_id, mod_log_events FROM guild_settings "
            "WHERE guild_id = ?",
            (guild_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return (row[0], row[1]) if row else (None, None)

    async def set_events(self, guild_id: int, key: str, events: str | None) -> None:
        column = _events_column(key)
        async with self.db.transaction():
            await self._conn.execute(
                f"INSERT INTO guild_settings (guild_id, {column}) VALUES (?, ?) "
                f"ON CONFLICT(guild_id) DO UPDATE SET {column} = excluded.{column}",
                (guild_id, events),
            )

    async def everywhere(self, key: str, fallback: str | None = None) -> list[int]:
        """The channel set for `key` in every server that set one. With a
        `fallback` type, servers that didn't set `key` use that one instead."""
        column = channel_type(key).key
        if fallback is not None:
            column = f"COALESCE({column}, {channel_type(fallback).key})"
        async with self._conn.execute(
            f"SELECT {column} FROM guild_settings WHERE {column} IS NOT NULL"
        ) as cursor:
            return [row[0] for row in await cursor.fetchall()]


def _events_column(key: str) -> str:
    """The events column of a type that has one; only known columns reach SQL."""
    column = channel_type(key).events_column
    if column is None:
        raise ValueError(f"{key} has no events to choose")
    return column
