import aiosqlite

from logger import setup_logger
from utils.database_errors import db_error_handler

logger = setup_logger("WorkDatabaseManager")


class WorkDatabaseManager:
    def __init__(self, connection: aiosqlite.Connection, db_manager):
        self.connection = connection
        self.db_manager = db_manager

    @db_error_handler
    async def get_user_work_stats(self, user_id: int):
        """Retrieve work stats for a user."""
        await self.db_manager._create_user_if_not_exists(user_id)

        async with self.connection.execute(
            "SELECT * FROM user_work_stats WHERE user_id = ?", (user_id,)
        ) as cursor:
            work_stats = await cursor.fetchone()

        return {"work_stats": work_stats}
