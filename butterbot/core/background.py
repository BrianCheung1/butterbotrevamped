"""Work started outside a command or job (a heist countdown, a patch notes
post, greying out old panels): `run(coro, name)` instead of
`asyncio.create_task`.

A bare task's error is only reported when Python cleans the task up ("Task
exception was never retrieved"), late or never, with no context. `run` keeps
the task until it ends and logs a failure at once, named, so it reaches the
error log.
"""

import asyncio
from collections.abc import Coroutine

from butterbot.core.logger import setup_logger

logger = setup_logger("Background")

_running: set[asyncio.Task] = set()  # kept until done: a task can't vanish


def run(coro: Coroutine, name: str) -> asyncio.Task:
    """Start `coro` now; a failure is logged as "Background: {name}"."""
    task = asyncio.get_running_loop().create_task(coro, name=name)
    _running.add(task)
    task.add_done_callback(_ended)
    return task


def _ended(task: asyncio.Task) -> None:
    _running.discard(task)
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        name = f"Background: {task.get_name()}"
        logger.error(f"{name} failed: {error}", exc_info=error, extra={"command": name})
