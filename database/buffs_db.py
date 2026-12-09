from datetime import UTC, datetime

import aiosqlite

from logger import setup_logger
from utils.database_errors import db_error_handler

logger = setup_logger("BuffsDatabaseManager")


def _parse_time(text: str) -> datetime:
    """Stored as "YYYY-MM-DD HH:MM:SS" (UTC); older rows used ISO text with a T."""
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class BuffsDatabaseManager:
    def __init__(self, connection: aiosqlite.Connection, db_manager):
        self.connection = connection
        self.db_manager = db_manager

    @db_error_handler
    async def get_buffs(self, user_id: int) -> dict:
        """
        Retrieves the active buffs for a user.
        :param user_id: Discord user ID.
        :return: A dictionary where keys are buff types (e.g., 'mining_xp') and values are dicts with 'multiplier' and 'expires_at'.
        """
        await self.db_manager._create_user_if_not_exists(user_id)
        query = """
        SELECT buff_type, multiplier, expires_at
        FROM user_buffs
        WHERE user_id = ? AND datetime(expires_at) > datetime('now')
        """
        async with self.connection.execute(query, (user_id,)) as cursor:
            rows = await cursor.fetchall()
        return {
            row["buff_type"]: {
                "multiplier": row["multiplier"],
                "expires_at": _parse_time(row["expires_at"]),
            }
            for row in rows
        }
