"""Posts errors to the error log channel, and crashes, restarts and connection
trouble to the crash log channel (or the error log, where no crash log is set).

The owner picks the channels in /notifications (only they see the options).
A logging handler collects every error the bot logs: failed commands, broken
buttons, background tasks, Discord connection problems. A loop posts them a
few seconds later, with repeats collapsed and a cap per batch so a burst
can't flood the channel.
"""

import asyncio
import logging
import re
import subprocess
from collections import deque
from datetime import datetime

import discord
from discord.ext import commands, tasks

from butterbot.core.clock import utcnow
from butterbot.core.crash import take_crash
from butterbot.core.logger import setup_logger
from butterbot.core.scheduling import is_live
from butterbot.features.errorlog import report, repository
from butterbot.features.errorlog.report import OWN_LOGGER

logger = setup_logger(OWN_LOGGER)

KEY = "error_log_channel_id"  # failed commands and other errors
CRASH_KEY = "crash_log_channel_id"  # starts, crashes, connection trouble
EVERY = 5  # seconds between posts
MAX_POSTS = 5  # reports per batch; the rest are counted
RECONNECT_WORTH_SAYING = 60  # seconds offline before a reconnect is reported


class ErrorLogHandler(logging.Handler):
    """Keeps the records the error log should post. Safe from any thread."""

    def __init__(self, keep: int = 200) -> None:
        super().__init__(level=logging.WARNING)
        self.pending: deque[logging.LogRecord] = deque(maxlen=keep)
        self.dropped = 0

    def emit(self, record: logging.LogRecord) -> None:
        if not report.forwards(record):
            return
        if len(self.pending) == self.pending.maxlen:
            self.dropped += 1
        self.pending.append(record)

    def take(self) -> tuple[list[logging.LogRecord], int]:
        records = []
        while self.pending:
            records.append(self.pending.popleft())
        dropped, self.dropped = self.dropped, 0
        return records, dropped


def _git(*args: str) -> str | None:
    """A git command's output, or None outside a git checkout or on failure."""
    try:
        out = subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def git_version() -> str | None:
    """'a1b2c3d Merge pull request #33…', or None outside a git checkout."""
    return (_git("log", "-1", "--format=%h %s") or "").strip() or None


def head_commit() -> str | None:
    return (_git("rev-parse", "HEAD") or "").strip() or None


def current_branch() -> str | None:
    """'main', a test branch's name, or 'HEAD' when no branch is checked out."""
    return (_git("rev-parse", "--abbrev-ref", "HEAD") or "").strip() or None


def changes_since(old: str) -> list[report.Change] | None:
    """What was merged since `old`, newest first; None if git can't tell
    (e.g. `old` is no longer in the history)."""
    log = _git("log", "--first-parent", "--format=%s%x1f%b%x1e", f"{old}..HEAD")
    return None if log is None else report.parse_changes(log)


def repo_url() -> str | None:
    """'https://github.com/owner/repo' from the origin remote, for PR links."""
    url = (_git("remote", "get-url", "origin") or "").strip()
    match = re.match(r"(?:https://|git@)github\.com[/:](.+?)(?:\.git)?/?$", url)
    return f"https://github.com/{match.group(1)}" if match else None


class ErrorLog(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.handler = ErrorLogHandler()
        self.started = False
        self.disconnected_at: datetime | None = None

    async def cog_load(self) -> None:
        if not is_live(self.bot):
            return  # tests: nowhere to post
        logging.getLogger().addHandler(self.handler)
        self.post_errors.start()

    async def cog_unload(self) -> None:
        logging.getLogger().removeHandler(self.handler)
        self.post_errors.cancel()

    # ---------------- Posting ----------------

    async def _channels(self, key: str) -> list:
        fallback = KEY if key == CRASH_KEY else None
        channels, _ = await self.bot.channels.channels_for(self.bot, key, fallback)
        return channels  # missing ones aren't logged: that would post here again

    async def post(self, *embeds: discord.Embed, key: str = KEY) -> None:
        for channel in await self._channels(key):
            for embed in embeds:
                try:
                    await channel.send(embed=embed)
                except discord.HTTPException as e:
                    # A warning from this logger is never forwarded: no loop.
                    logger.warning(f"Couldn't post to the error log: {e}")
                    break

    @tasks.loop(seconds=EVERY)
    async def post_errors(self) -> None:
        records, dropped = self.handler.take()
        errors = [r for r in records if not report.is_connection(r)]
        connection = [r for r in records if report.is_connection(r)]
        await self._post_batch(errors, dropped, KEY)
        await self._post_batch(connection, 0, CRASH_KEY)

    async def _post_batch(self, records, dropped: int, key: str) -> None:
        if not records and not dropped:
            return
        reports = report.group(records)
        shown = reports[:MAX_POSTS]
        embeds = [report.report_embed(r) for r in shown]
        skipped = sum(r.count for r in reports[MAX_POSTS:]) + dropped
        if skipped:
            embeds.append(report.overflow_embed(skipped))
        await self.post(*embeds, key=key)

    @post_errors.before_loop
    async def _wait_until_ready(self) -> None:
        await self.bot.wait_until_ready()

    @post_errors.error
    async def _loop_failed(self, error: Exception) -> None:
        logger.warning(f"The error log loop stopped: {error!r}; restarting it")
        self.post_errors.restart()

    # ---------------- Start, disconnect, reconnect ----------------

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if self.started:
            await self._reconnected()
            return
        self.started = True
        uptime = getattr(self.bot, "uptime", None)
        head = await asyncio.to_thread(head_commit)
        branch = await asyncio.to_thread(current_branch)
        # A branch under test isn't released: list nothing and remember nothing,
        # so its changes are listed once, when the merge reaches main. A
        # detached checkout ("HEAD") isn't a test branch: it reports as before.
        testing = branch if branch not in (None, "HEAD", report.MAIN_BRANCH) else None
        changes = None if testing else await self._changes(head)
        embed = report.startup_embed(
            uptime.last_run if uptime else None,
            utcnow(),
            crash=take_crash(),
            version=await asyncio.to_thread(git_version),
            failed=getattr(self.bot, "failed_cogs", None),
            servers=len(self.bot.guilds),
            changes=changes,
            repo_url=await asyncio.to_thread(repo_url) if changes else None,
            testing=testing,
        )
        await self.post(embed, key=CRASH_KEY)
        if head and not testing:
            await self._save_commit(head)

    # ---------------- What changed since the last start ----------------

    async def _changes(self, head: str | None) -> list[report.Change] | None:
        last = await repository.last_commit(self.bot.database)
        if head is None or last is None:
            return None  # unknown: not a git checkout, or the first tracked start
        if last == head:
            return []
        return await asyncio.to_thread(changes_since, last)

    async def _save_commit(self, head: str) -> None:
        await repository.save_commit(self.bot.database, head)

    @commands.Cog.listener()
    async def on_disconnect(self) -> None:
        if self.disconnected_at is None:
            self.disconnected_at = utcnow()

    @commands.Cog.listener()
    async def on_resumed(self) -> None:
        await self._reconnected()

    async def _reconnected(self) -> None:
        if self.disconnected_at is None:
            return
        away = utcnow() - self.disconnected_at
        self.disconnected_at = None
        if away.total_seconds() >= RECONNECT_WORTH_SAYING:
            await self.post(report.reconnected_embed(away), key=CRASH_KEY)


async def setup(bot) -> None:
    await bot.add_cog(ErrorLog(bot))
