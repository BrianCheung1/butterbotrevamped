import asyncio
from contextlib import asynccontextmanager

import aiosqlite

from logger import setup_logger

from .ai_db import AIDatabaseManager
from .bank_db import BankDatabaseManager
from .game_db import GameDatabaseManager
from .guild_db import GuildSettingsDatabaseManager
from .inventory_db import InventoryDatabaseManager
from .message_logger_db import MessageLoggerDatabaseManager
from .movies_db import MoviesDatabaseManager
from .patch_notes_db import PatchNotesDatabaseManager
from .players_db import PlayersDatabaseManager
from .reminders_db import RemindersDatabaseManager
from .steam_games_db import SteamGamesDatabaseManager
from .user_db import UserDatabaseManager

logger = setup_logger("DatabaseManager")


class DatabaseManager:
    def __init__(self, *, connection: aiosqlite.Connection) -> None:
        self.connection = connection
        self.connection.row_factory = aiosqlite.Row

        self._user_creation_cache = set()

        # Every command shares this one connection, so only one transaction
        # can be open at a time. The lock queues them; _tx_owner lets a
        # transaction started inside another (same task) join the outer one.
        self._tx_lock = asyncio.Lock()
        self._tx_owner: asyncio.Task | None = None

        # Economy Database
        self.user_db = UserDatabaseManager(connection, self)
        self.game_db = GameDatabaseManager(connection, self)
        self.bank_db = BankDatabaseManager(connection, self)
        self.inventory_db = InventoryDatabaseManager(connection, self)

        # Valorant Database
        self.players_db = PlayersDatabaseManager(connection, self)

        # Movies Database
        self.movies_db = MoviesDatabaseManager(connection, self)

        # Guild Database
        self.guild_db = GuildSettingsDatabaseManager(connection, self)

        # AI Database
        self.ai_db = AIDatabaseManager(connection, self)

        # Steam Games Database
        self.steam_games_db = SteamGamesDatabaseManager(connection, self)

        # Patch Notes Database
        self.patch_notes_db = PatchNotesDatabaseManager(connection, self)

        # Reminders Database
        self.reminders_db = RemindersDatabaseManager(connection, self)

        self.message_db = MessageLoggerDatabaseManager(connection, self)

    @asynccontextmanager
    async def transaction(self):
        """
        Run the block in one database transaction: all of it commits, or none.

        Transactions are queued, so two commands never interleave. A
        transaction opened inside another one in the same task joins it.

        Usage:
            async with db_manager.transaction():
                await connection.execute(...)
                await connection.execute(...)
        """
        task = asyncio.current_task()
        if self._tx_owner is task:
            yield
            return

        async with self._tx_lock:
            self._tx_owner = task
            try:
                await self.connection.execute("BEGIN IMMEDIATE")
                try:
                    yield
                    await self.connection.commit()
                except BaseException:
                    await self.connection.rollback()
                    raise
            finally:
                self._tx_owner = None

    async def _create_user_if_not_exists(self, user_id: int) -> None:
        """
        Create user if not exists. Uses in-memory cache to avoid redundant queries.

        IMPROVEMENT: Cache tracks which users have been created in this session,
        eliminating hundreds of redundant SELECT queries.
        """
        # IMPROVEMENT #1: Check cache first
        if user_id in self._user_creation_cache:
            return

        async with self.connection.execute(
            "SELECT 1 FROM users WHERE user_id = ?", (user_id,)
        ) as cursor:
            user_exists = await cursor.fetchone()

        if not user_exists:
            await self.create_user(user_id)

        # Mark as cached (even if already exists)
        self._user_creation_cache.add(user_id)

    async def create_user(self, user_id: int) -> None:
        """Create a new user with all related tables."""
        queries = [
            ("INSERT INTO users (user_id, balance) VALUES (?, ?)", (user_id, 0)),
            ("INSERT INTO user_game_stats (user_id) VALUES (?)", (user_id,)),
            ("INSERT INTO user_heist_stats (user_id) VALUES (?)", (user_id,)),
            ("INSERT INTO user_steal_stats (user_id) VALUES (?)", (user_id,)),
            ("INSERT INTO user_player_stats (user_id) VALUES (?)", (user_id,)),
            ("INSERT INTO user_bank_stats (user_id) VALUES (?)", (user_id,)),
            ("INSERT INTO user_work_stats (user_id) VALUES (?)", (user_id,)),
            ("INSERT INTO user_equipped_tools (user_id) VALUES (?)", (user_id,)),
        ]
        try:
            async with self.transaction():
                for query, params in queries:
                    await self.connection.execute(query, params)
        except Exception as e:
            logger.error(f"Error creating user {user_id}: {e}")
