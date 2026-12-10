"""Scheduled jobs that survive their own errors.

An uncaught exception inside a `tasks.loop` stops that loop for good, so one
bad night would end the daily interest, draws or posts until a restart. Put
`@keep_running` under `@tasks.loop`: the error is logged (and so reaches the
error log channel) and the loop runs again next time.

    @tasks.loop(time=midnight)
    @keep_running
    async def daily_interest(self): ...
"""

import functools
from collections.abc import Awaitable, Callable

from butterbot.core.logger import setup_logger

logger = setup_logger("Scheduler")


def keep_running[**P](
    job: Callable[P, Awaitable[None]],
) -> Callable[P, Awaitable[None]]:
    @functools.wraps(job)
    async def run(*args: P.args, **kwargs: P.kwargs) -> None:
        try:
            await job(*args, **kwargs)
        except Exception:
            logger.exception(f"Scheduled job {job.__qualname__} failed")

    return run
