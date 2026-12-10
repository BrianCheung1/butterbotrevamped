"""The error log's embeds, built from log records. No Discord calls here."""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color, clip
from butterbot.core.uptime import LastRun

ANSI = re.compile(r"\x1b\[[0-9;]*m")
TRACEBACK_CHARS = 1800
OWN_LOGGER = "ErrorLog"  # its own messages are never forwarded (no loops)


def is_connection(record: logging.LogRecord) -> bool:
    """Discord connection trouble: it goes to the crash log, not the error log."""
    return record.name == "discord.gateway"


def strip_ansi(text: str) -> str:
    return ANSI.sub("", text)


def forwards(record: logging.LogRecord) -> bool:
    """Errors from anywhere, plus Discord connection warnings (a frozen or
    lagging bot shows up there first)."""
    if record.name == OWN_LOGGER:
        return False
    if record.levelno >= logging.ERROR:
        return True
    return record.levelno >= logging.WARNING and record.name == "discord.gateway"


def duration(delta: timedelta) -> str:
    """'45 seconds', '12 minutes', '3 hours 5 minutes', '2 days 4 hours'."""
    seconds = max(0, int(delta.total_seconds()))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, seconds = divmod(rest, 60)
    parts = [(days, "day"), (hours, "hour"), (minutes, "minute"), (seconds, "second")]
    named = [f"{n} {unit}" + ("" if n == 1 else "s") for n, unit in parts if n]
    return " ".join(named[:2]) or "0 seconds"


@dataclass
class Report:
    """One error, or the same error several times in a row."""

    record: logging.LogRecord
    count: int = 1

    @property
    def key(self) -> tuple:
        r = self.record
        command = getattr(r, "command", None)
        first_line = (strip_ansi(r.getMessage()).splitlines() or [""])[0][:200]
        return (r.name, r.levelno, command, command or first_line)


def group(records: list[logging.LogRecord]) -> list[Report]:
    """Collapse repeats of the same error into one report with a count."""
    reports: dict[tuple, Report] = {}
    for record in records:
        report = Report(record)
        if report.key in reports:
            reports[report.key].count += 1
        else:
            reports[report.key] = report
    return list(reports.values())


def _traceback(record: logging.LogRecord) -> str | None:
    if not record.exc_info:
        return None
    text = logging.Formatter().formatException(record.exc_info)
    if len(text) > TRACEBACK_CHARS:
        text = "…" + text[-TRACEBACK_CHARS:]
    return text


def _exception_line(record: logging.LogRecord) -> str | None:
    """'KeyError: 'x'' for the error behind a failed command."""
    if not record.exc_info or record.exc_info[1] is None:
        return None
    error = record.exc_info[1]
    error = getattr(error, "original", error)  # the command's own error
    text = str(error)
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


def report_embed(report: Report) -> discord.Embed:
    record = report.record
    command = getattr(record, "command", None)
    times = f" (×{report.count})" if report.count > 1 else ""
    when = datetime.fromtimestamp(record.created, UTC)
    if command:
        title = f"❌ {command} failed{times}"
        summary = _exception_line(record) or strip_ansi(record.getMessage())
        description = f"**{clip(summary, 500)}**"
    else:
        icon = "🔥" if record.levelno >= logging.CRITICAL else "⚠️"
        level = "Warning" if record.levelno < logging.ERROR else "Error"
        title = f"{icon} {level} in {record.name}{times}"
        description = clip(strip_ansi(record.getMessage()), 1000)
    trace = _traceback(record)
    if trace:
        description += f"\n```py\n{trace}\n```"
    embed = embeds.make(
        title,
        description=description,
        color=Color.WARNING if record.levelno < logging.ERROR else Color.FAILURE,
        timestamp=when,
    )
    for name, attr in (("Who", "user"), ("Where", "where"), ("Options", "options")):
        value = getattr(record, attr, None)
        if value:
            embed.add_field(name=name, value=clip(value), inline=attr != "options")
    return embed


def overflow_embed(skipped: int) -> discord.Embed:
    return embeds.make(
        f"⚠️ {skipped} more error(s) not shown",
        description="Too many at once. The rest are in the bot's log file.",
        color=Color.WARNING,
    )


def startup_embed(
    last_run: LastRun | None,
    now: datetime,
    *,
    crash: str | None = None,
    version: str | None = None,
    failed: list[str] | None = None,
    servers: int = 0,
) -> discord.Embed:
    if last_run is None:
        embed = embeds.make("🟢 Butterbot started", color=Color.SUCCESS)
    elif last_run.clean:
        embed = embeds.make(
            "🟢 Butterbot restarted",
            description=(
                "It stopped cleanly (an update, a restart or /shutdown) "
                f"{embeds.relative(last_run.last_seen)}."
            ),
            color=Color.SUCCESS,
        )
    else:
        reason = (
            "It crashed. The error is below."
            if crash
            else "It stopped without shutting down: it crashed, the process "
            "was killed, or the machine restarted or lost power."
        )
        embed = embeds.make(
            "🔴 Butterbot is back after stopping unexpectedly",
            description=(
                f"{reason}\nLast seen around {embeds.relative(last_run.last_seen)}."
            ),
            color=Color.FAILURE,
        )
    if crash:
        embed.description += f"\n```py\n{crash[-TRACEBACK_CHARS:]}\n```"
    if last_run is not None and last_run.last_seen:
        embed.add_field(name="Offline for", value=duration(now - last_run.last_seen))
    if version:
        embed.add_field(name="Version", value=clip(version, 200))
    embed.add_field(name="Servers", value=str(servers))
    if failed:
        embed.add_field(
            name="❌ Features that didn't load",
            value=clip("\n".join(failed)),
            inline=False,
        )
    return embed


def reconnected_embed(away: timedelta) -> discord.Embed:
    return embeds.make(
        "🟡 Reconnected to Discord",
        description=(
            f"The bot lost its connection to Discord for {duration(away)}. "
            "Commands didn't work during that time."
        ),
        color=Color.WARNING,
    )
