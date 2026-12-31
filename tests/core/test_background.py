"""core.background: work started outside a command is logged when it fails."""

import asyncio

from butterbot.core import background


async def test_a_failure_is_logged_at_once_with_its_name(caplog):
    async def broken():
        raise RuntimeError("boom")

    task = background.run(broken(), "Heist countdown")
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0)  # the done callback
    [record] = [r for r in caplog.records if r.levelname == "ERROR"]
    assert record.command == "Background: Heist countdown" and record.exc_info
    assert task not in background._running


async def test_a_cancelled_task_is_not_an_error(caplog):
    task = background.run(asyncio.sleep(10), "Music leave when idle")
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0)
    assert not [r for r in caplog.records if r.levelname == "ERROR"]
