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

from butterbot.core.changelog import released_version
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
    rename_commands,
    rename_tables,
    retype_columns,
)
from butterbot.core.uptime import Uptime
from butterbot.core.views import PANELS
from butterbot.features.economy.service import EconomyService
from butterbot.features.gambling.service import GamblingService
from butterbot.services import build_services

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
            # Nothing the bot posts should ping: an embed never does, but text
            # in a V2 card (core.layout) pings like a message would.
            allowed_mentions=discord.AllowedMentions.none(),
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
        self.version: str | None = None  # e.g. '1.17.0'; None on a test branch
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
        from butterbot.core import checks  # reads .env on import: after load_dotenv

        self.owner_ids = checks.owners(self.application)
        self.logger.info(
            f"Bot owners (Developer Portal + OWNER_ID): {len(self.owner_ids)}"
        )
        self.version = await asyncio.to_thread(released_version)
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
            moved = await rename_commands(db)
            if moved:
                self.logger.info(f"Renamed command counts: {', '.join(moved)}")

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
        services = build_services(self.database, self.uptime)
        self.economy = services.economy
        self.gambling = services.gambling
        self.work = services.work
        self.steal = services.steal
        self.heist = services.heist
        self.lottery = services.lottery
        self.stats = services.stats
        self.patchnotes = services.patchnotes
        self.channels = services.channels
        self.message_logs = services.message_logs
        self.command_usage = services.command_usage
        self.riot_links = services.riot_links
        self.bets = services.bets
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
        from butterbot.core.checks import DEV_GUILD  # after load_dotenv

        try:
            synced = await sync_changed(self.tree, self.database, [DEV_GUILD])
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

    async def close(self) -> None:
        """
        Graceful shutdown: close the DB connection before the event loop stops.
        Without this, aiosqlite can log "Future exception was never retrieved"
        warnings and WAL checkpoint may not flush cleanly to disk.
        """
        # First, while Discord is still connected: grey out every open panel,
        # so a restart leaves greyed buttons instead of ones that fail.
        await PANELS.close_all()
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
