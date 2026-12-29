"""The rotating status under the bot's name."""

from types import SimpleNamespace

import discord

from butterbot.features.info.cog import Info
from butterbot.features.info.rules import MAX_LENGTH, status_lines
from butterbot.features.lottery.rules import JACKPOT_START
from tests.fakes import FakeBot


def test_the_lines_in_order():
    assert status_lines("1.93.1", 20, 12_400) == [
        "/help to get started",
        "In 20 servers",
        "Tonight's jackpot: $12,400 • /lottery",
        "v1.93.1 • /patchnotes",
    ]
    assert status_lines("1.0.0", 1, 0)[1] == "In 1 server"


def test_no_version_line_on_a_branch_under_test():
    assert len(status_lines(None, 3, 100)) == 3


def test_a_huge_jackpot_still_fits():
    assert all(len(line) <= MAX_LENGTH for line in status_lines("1.0.0", 9, 10**60))


async def test_each_run_shows_the_next_line_and_wraps(db):
    bot = FakeBot(db)
    bot.version = None  # three lines
    bot.guilds = [object(), object()]
    shown = []

    async def change_presence(*, activity):
        shown.append(activity)

    bot.change_presence = change_presence
    cog = Info(bot)
    for _ in range(4):
        await cog.rotate_status.coro(cog)

    assert all(isinstance(a, discord.CustomActivity) for a in shown)
    assert [a.name for a in shown] == [
        "/help to get started",
        "In 2 servers",
        f"Tonight's jackpot: ${JACKPOT_START:,} • /lottery",
        "/help to get started",
    ]

    await cog.on_ready()  # a reconnect shows the line it last showed again
    assert shown[-1].name == "/help to get started"
    await cog.rotate_status.coro(cog)  # then the rotation carries on
    assert shown[-1].name == "In 2 servers"


async def test_a_dropped_connection_is_not_an_error(db):
    bot = FakeBot(db)

    async def change_presence(*, activity):
        raise discord.ConnectionClosed(SimpleNamespace(close_code=1006), shard_id=None)

    bot.change_presence = change_presence
    cog = Info(bot)
    await cog.show_status(0)  # no exception: on_ready shows it after reconnecting
