import asyncio
import os
import signal
import sys
import traceback
from collections import Counter
from datetime import datetime

import aiosqlite
import discord
from discord.ext import commands
from dotenv import load_dotenv

from butterbot.core.clock import utcnow
from butterbot.core.command_sync import sync_changed
from butterbot.core.crash import save_crash
from butterbot.core.database import DatabaseManager
from butterbot.core.extensions import discover
from butterbot.core.logger import setup_logger
from butterbot.core.migrations import (
    add_missing_columns,
    convert_iso_times,
    drop_unused_columns,
    rename_tables,
    retype_columns,
)
from butterbot.core.uptime import Uptime
from butterbot.features.channels.repository import GuildSettingsRepository
from butterbot.features.channels.service import ChannelService
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.economy.service import EconomyService
from butterbot.features.gambling.repository import GamblingRepository
from butterbot.features.gambling.service import GamblingService
from butterbot.features.heist.repository import HeistRepository
from butterbot.features.heist.service import HeistService
from butterbot.features.info.repository import CommandUsageRepository
from butterbot.features.logs.repository import MessageLogRepository
from butterbot.features.lottery.repository import LotteryRepository
from butterbot.features.lottery.service import LotteryService
from butterbot.features.patchnotes.repository import PatchNoteRepository
from butterbot.features.patchnotes.service import PatchNoteService
from butterbot.features.stats.repository import StatsRepository
from butterbot.features.steal.repository import StealRepository
from butterbot.features.steal.service import StealService
from butterbot.features.work.repository import WorkRepository
from butterbot.features.work.service import WorkService

load_dotenv()

logger = setup_logger("Butterbot")

DB_PATH = os.path.join(
    os.path.realpath(os.path.dirname(__file__)), "database", "database.db"
)
SCHEMA_PATH = os.path.join(
    os.path.realpath(os.path.dirname(__file__)), "database", "schema.sql"
)


class MyBot(commands.Bot):
    def __init__(self, db_path: str = DB_PATH):
        super().__init__(
            command_prefix="`",
            intents=discord.Intents.all(),
            help_command=None,
        )
        self.logger = logger
        self.db_path = db_path
        self.failed_cogs: list[str] = []
        self.database: DatabaseManager | None = None
        self.uptime: Uptime | None = None
        self.economy: EconomyService | None = None
        self.gambling: GamblingService | None = None
        self._db_connection: aiosqlite.Connection | None = None
        self.invite_link = os.getenv("INVITE_LINK")
        self.active_blackjack_players: set[int] = set()
        self.start_time = utcnow()
        self.command_uses: Counter[str] = Counter()  # since start, for /bot-stats
        self.command_errors = 0

    async def setup_hook(self) -> None:
        """
        Called once after login, before connecting to the gateway.
        This is the correct place for one-time async initialization:
        database setup, cog loading, and background task prep.

        Unlike on_ready, this is guaranteed to run exactly once even
        if the bot reconnects after a network drop.
        """
        await self._init_db()
        await self._init_services()
        await self._load_cogs()
        await self._sync_commands()
        self._stop_cleanly_on_sigterm()

    def _stop_cleanly_on_sigterm(self) -> None:
        """systemd stops the bot with SIGTERM. Shut down properly then, so the
        error log reports a restart, not a crash. (Windows has no SIGTERM.)"""
        if self.application_id is None or sys.platform == "win32":
            return
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGTERM, lambda: loop.create_task(self.close()))

    async def _init_db(self) -> None:
        """
        Initialize the database: run schema migrations, open a persistent
        connection, and wire up all the database manager sub-classes.

        Keeping a single long-lived connection (stored on self._db_connection)
        means we can close it cleanly in close() rather than leaking it on
        reconnects, which was the bug with the old on_ready approach.
        """
        # Apply schema (CREATE TABLE IF NOT EXISTS is idempotent, safe to run on every start)
        async with aiosqlite.connect(self.db_path) as db:
            renamed = await rename_tables(db)  # before schema.sql makes new ones
            if renamed:
                self.logger.info(f"Renamed tables: {', '.join(renamed)}")
            with open(SCHEMA_PATH, encoding="utf-8") as f:
                await db.executescript(f.read())
            await db.commit()
            added = await add_missing_columns(db)
            if added:
                self.logger.info(f"Added columns: {', '.join(added)}")
            dropped = await drop_unused_columns(db)
            if dropped:
                self.logger.info(f"Dropped unused columns: {', '.join(dropped)}")
            retyped = await retype_columns(db)
            if retyped:
                self.logger.info(f"Changed column types: {', '.join(retyped)}")
            converted = await convert_iso_times(db)
            if converted:
                self.logger.info(f"Converted {converted} saved times to the DB format.")

        # Apply performance pragmas before handing the connection to the manager.
        # WAL mode allows concurrent reads during writes and is safer for bots
        # that have multiple cogs hitting the DB simultaneously.
        conn = await aiosqlite.connect(self.db_path)
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute(
            "PRAGMA synchronous=NORMAL"
        )  # safe with WAL, faster than FULL
        await conn.execute("PRAGMA cache_size=10000")  # ~40 MB page cache in memory
        await conn.execute("PRAGMA foreign_keys=ON")  # enforce FK constraints
        await conn.commit()

        self._db_connection = conn
        self.database = DatabaseManager(connection=conn)
        self.logger.info("Database initialised.")

    async def _init_services(self) -> None:
        """Build the feature services the cogs use, once the database is up."""
        self.uptime = Uptime(self.database)
        downtime = await self.uptime.record_startup()
        if downtime:
            self.logger.info(f"Bot was offline from {downtime[0]} to {downtime[1]}.")
        economy_repo = EconomyRepository(self.database)
        self.economy = EconomyService(economy_repo, self.uptime)
        bets = GamblingRepository(self.database, economy_repo)
        self.gambling = GamblingService(bets, economy_repo)
        self.work = WorkService(WorkRepository(self.database, economy_repo))
        self.steal = StealService(StealRepository(self.database, economy_repo))
        self.heist = HeistService(HeistRepository(self.database, economy_repo, bets))
        self.lottery = LotteryService(LotteryRepository(self.database, economy_repo))
        self.stats = StatsRepository(self.database)
        self.patchnotes = PatchNoteService(PatchNoteRepository(self.database))
        self.channels = ChannelService(GuildSettingsRepository(self.database))
        self.message_logs = MessageLogRepository(self.database)
        self.command_usage = CommandUsageRepository(self.database)
        resized = await self.economy.resize_banks()
        if resized:
            self.logger.info(f"Gave {resized} banks the space their level has now.")
        best = await self.economy.record_best_streaks()
        if best:
            self.logger.info(f"Recorded best daily streaks for {best} players.")
        relevelled = await self.work.recalculate_levels()
        if relevelled:
            self.logger.info(f"Updated work levels for {relevelled} players.")
        refunded = await self.gambling.refund_open_bets()
        if refunded:
            self.logger.info(
                f"Refunded {refunded} bets left open by the last shutdown."
            )

    async def _load_cogs(self) -> None:
        """Load every butterbot/features/<feature>/cog.py."""
        failed_cogs: list[str] = []
        loaded: list[str] = []
        for name in discover():
            try:
                await self.load_extension(name)
                loaded.append(name.split(".")[2])
            except Exception as e:
                failed_cogs.append(f"`{name}`: {e}")
                self.logger.error(f"Failed to load extension {name}: {e}")
        self.logger.info(f"Loaded {len(loaded)} features: {', '.join(loaded)}")

        self.failed_cogs = failed_cogs
        if failed_cogs:
            self.logger.error(
                "Failed to load the following cogs:\n" + "\n".join(failed_cogs)
            )

    async def _sync_commands(self) -> None:
        """Send changed slash commands to Discord, so a deploy never needs /sync."""
        if self.application_id is None:
            return  # not logged in (tests)
        dev_guild = os.getenv("DEV_GUILD_ID")
        guilds = [discord.Object(int(dev_guild))] if dev_guild else []
        try:
            synced = await sync_changed(self.tree, self.database, guilds)
        except discord.HTTPException as e:
            self.logger.error(f"Couldn't sync slash commands: {e}")
            return
        if synced:
            self.logger.info(f"Synced changed slash commands: {', '.join(synced)}")

    async def on_ready(self) -> None:
        """
        Fired every time the bot (re)connects to Discord — including after
        network drops. Only do gateway-dependent work here (presence, cache
        warm-up). Never put one-time init here.
        """
        self.logger.info("-------------------")
        self.logger.info(f"Date: {datetime.now().strftime('%Y-%m-%d')}")
        self.logger.info(f"Time: {datetime.now().strftime('%H:%M:%S')}")
        self.logger.info(f"Logged in as {self.user} (ID: {self.user.id})")
        self.logger.info(f"Ping: {round(self.latency * 1000)} ms")
        self.logger.info("-------------------")

        # Set presence — needs the gateway, so it belongs here.
        activity = discord.Game(name="Butterbot")
        await self.change_presence(status=discord.Status.online, activity=activity)

    async def close(self) -> None:
        """
        Graceful shutdown: close the DB connection before the event loop stops.
        Without this, aiosqlite can log "Future exception was never retrieved"
        warnings and WAL checkpoint may not flush cleanly to disk.
        """
        self.logger.info("Shutting down — closing database connection...")
        if self._db_connection and self.uptime:
            try:
                await self.uptime.record_stop()  # so the next start isn't a "crash"
            except Exception as e:
                self.logger.warning(f"Couldn't record the clean stop: {e}")
        if self._db_connection:
            await self._db_connection.close()
            self.logger.info("Database connection closed.")
        await super().close()

    async def on_message(self, message: discord.Message) -> None:
        if message.author == self.user or message.author.bot:
            return
        await self.process_commands(message)


def main() -> None:
    try:
        bot = MyBot()
        bot.run(os.getenv("TOKEN"))
    except discord.LoginFailure:
        logger.error("Invalid token provided. Please check your .env file.")
    except Exception as e:
        logger.error(f"An error occurred: {e}")
        save_crash(traceback.format_exc())  # reported by the error log next start
        raise


if __name__ == "__main__":
    main()
