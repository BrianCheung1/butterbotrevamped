"""Scheduled jobs that survive their own errors, and a record of how they're doing.

An uncaught exception inside a `tasks.loop` stops that loop for good, so one
bad night would end the daily interest, draws or posts until a restart. Put
`@keep_running` under `@tasks.loop`: the error is logged (and so reaches the
error log channel) and the loop runs again next time.

    @tasks.loop(time=midnight)
    @keep_running
    async def daily_interest(self): ...

`start_jobs` lists every job it starts and `@keep_running` notes each run, so
/bot-stats can show them all (`jobs()`). A job can add a line of progress with
`note(loop, text)`; other background work with no loop uses `activity`.
"""

import functools
import inspect
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from discord.ext import tasks

from butterbot.core.activity import Activity
from butterbot.core.activity import start as start_activity
from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger

logger = setup_logger("Scheduler")


@dataclass
class Run:
    at: datetime  # when the last run finished
    ok: bool


@dataclass
class Job:
    name: str  # "Valorant • Refetch games"
    loop: tasks.Loop
    last: Run | None = None
    note: str | None = None  # the job's own progress line
    about: str = ""  # what it does: its docstring, as one line


_runs: dict[str, Run] = {}  # job qualname -> its last run
_notes: dict[str, str] = {}  # job qualname -> progress line
_loops: dict[str, tasks.Loop] = {}  # job qualname -> its loop, once started
_activities: dict[str, str] = {}  # other background work: name -> status


def keep_running[**P](
    job: Callable[P, Awaitable[None]],
) -> Callable[P, Awaitable[None]]:
    @functools.wraps(job)
    async def run(*args: P.args, **kwargs: P.kwargs) -> None:
        # Errors logged during the job say which job it was.
        start_activity(Activity(f"Scheduled job {job.__qualname__}"))
        try:
            await job(*args, **kwargs)
        except Exception:
            logger.exception(f"Scheduled job {job.__qualname__} failed")
            _runs[job.__qualname__] = Run(utcnow(), ok=False)
        else:
            _runs[job.__qualname__] = Run(utcnow(), ok=True)

    return run


def is_live(bot) -> bool:
    """Logged in to Discord. Tests load every cog without logging in."""
    return bot.application_id is not None


def start_jobs(bot, *loops: tasks.Loop) -> None:
    """Start a cog's scheduled jobs, but only on a logged-in bot: each waits for
    the bot to be ready, which a test bot never is."""
    if is_live(bot):
        for loop in loops:
            _loops[_key(loop)] = loop
            loop.start()


def note(loop: tasks.Loop, text: str | None) -> None:
    """Set (or clear, with None) the progress line a job shows on /bot-stats."""
    if text is None:
        _notes.pop(_key(loop), None)
    else:
        _notes[_key(loop)] = text


def finish_by(
    left: int, per_run: int, every: timedelta, now: datetime | None = None
) -> datetime:
    """When a job doing `per_run` items every `every` gets through `left`
    more at this pace: the estimate a backfill's note shows."""
    runs = -(-left // per_run)  # rounded up
    return (now or utcnow()) + runs * every


def activity(name: str, text: str | None) -> None:
    """Background work that isn't a scheduled job, e.g. "Valorant stats
    loading": its status on /bot-stats, or None once there's nothing to show."""
    if text is None:
        _activities.pop(name, None)
    else:
        _activities[name] = text


def jobs() -> list[Job]:
    """Every started job, by name."""
    found = [
        Job(_title(key), loop, _runs.get(key), _notes.get(key), _about(loop))
        for key, loop in _loops.items()
    ]
    return sorted(found, key=lambda j: j.name)


def activities() -> dict[str, str]:
    return dict(sorted(_activities.items()))


def _about(loop: tasks.Loop) -> str:
    """The job's docstring up to its first blank line, as one line."""
    doc = inspect.getdoc(loop.coro) or ""
    return " ".join(doc.partition("\n\n")[0].split())


def _key(loop: tasks.Loop) -> str:
    return loop.coro.__qualname__


def _title(qualname: str) -> str:
    """'Valorant.download_games' -> 'Valorant • Download games'."""
    owner, _, name = qualname.rpartition(".")
    words = name.strip("_").replace("_", " ").capitalize()
    owner = re.sub(r"Cog$", "", owner.rpartition(".")[2])
    return f"{owner} • {words}" if owner else words
