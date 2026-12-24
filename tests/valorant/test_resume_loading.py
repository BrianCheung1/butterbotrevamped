"""/valorant stats messages still loading when the bot restarts."""

import asyncio
from datetime import timedelta

import discord
import pytest

from butterbot.core.clock import utcnow
from butterbot.features.valorant import cog as cog_module
from butterbot.features.valorant.repository import (
    GameRepository,
    LoadingMessage,
    LoadingRepository,
)
from butterbot.features.valorant.service import ValorantService
from tests.fakes import layout_text
from tests.valorant.test_live_sync import FakeApi, season_games
from tests.valorant.test_rules import NOW as T0


class Message:
    def __init__(self, message_id=1):
        self.id = message_id
        self.edits = []

    async def edit(self, **kwargs):
        self.edits.append(kwargs)


class Bot:
    application_id = 99

    def __init__(self, channel=None):
        self.channel = channel

    async def wait_until_ready(self):
        pass

    def get_channel(self, channel_id):
        return self.channel


def entry(minutes_ago: float, message_id: int = 1) -> LoadingMessage:
    return LoadingMessage(
        message_id, 5, "token", 7, "me", "NA1", "na", "act",
        utcnow() - timedelta(minutes=minutes_ago),
    )  # fmt: skip


@pytest.fixture
def make_cog(db):
    def make(bot):
        api = FakeApi(season_games())
        svc = ValorantService(api, None, GameRepository(db))

        class Service:  # the fake games are dated from T0
            async def stats(self, *args, background=False):
                return await svc.stats(*args, T0, background=background)

            saved_game = svc.saved_game

        cog = object.__new__(cog_module.Valorant)
        cog.bot, cog.service, cog.api = bot, Service(), api
        cog.loading = LoadingRepository(db)
        cog._loading = set()
        return cog

    return make


async def test_loading_messages_are_saved_and_forgotten(db):
    repo = LoadingRepository(db)
    await repo.add(entry(1, message_id=3))
    (saved,) = await repo.all()
    assert (saved.message_id, saved.token, saved.period) == (3, "token", "act")
    await repo.remove(3)
    assert await repo.all() == []


async def test_a_restart_carries_on_loading(make_cog, monkeypatch):
    message = Message()

    class Webhook:
        async def fetch_message(self, message_id):
            assert message_id == 1
            return message

    monkeypatch.setattr(discord.Webhook, "partial", lambda *a, **k: Webhook())
    cog = make_cog(Bot())
    await cog.loading.add(entry(2))
    await cog._resume_loading()
    await asyncio.gather(*cog._loading)
    last = message.edits[-1]
    assert last["embed"] is None and "Loading" not in layout_text(last["view"])
    assert await cog.loading.all() == []


async def test_too_old_to_resume_shows_the_final_state(make_cog):
    message = Message()

    class Channel:
        async def fetch_message(self, message_id):
            return message

    cog = make_cog(Bot(Channel()))
    await cog.loading.add(entry(30))
    await cog._resume_loading()
    assert message.edits and "Updates by itself" not in layout_text(
        message.edits[-1]["view"]
    )
    assert await cog.loading.all() == []


async def test_unreachable_message_is_forgotten(make_cog, monkeypatch):
    class Webhook:
        async def fetch_message(self, message_id):
            raise discord.NotFound(type("R", (), {"status": 404, "reason": ""})(), "")

    monkeypatch.setattr(discord.Webhook, "partial", lambda *a, **k: Webhook())
    cog = make_cog(Bot(channel=None))
    cog.bot.fetch_channel = None  # DMs: no channel to fall back on
    await cog.loading.add(entry(2))
    await cog._resume_loading()
    assert await cog.loading.all() == []


async def test_shutdown_keeps_the_message_for_the_next_start(make_cog):
    cog = make_cog(Bot())
    saved = entry(0)
    await cog.loading.add(saved)

    async def forever(*args, **kwargs):
        await asyncio.sleep(3600)

    cog._finish_loading = forever
    task = asyncio.create_task(cog._run_loading(None, saved, 60))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert [e.message_id for e in await cog.loading.all()] == [1]
