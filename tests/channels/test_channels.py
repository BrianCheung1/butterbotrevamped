"""Channel settings and posting to them, against a real database and a fake bot."""

from types import SimpleNamespace

import discord
import pytest

from butterbot.features.channels.repository import GuildSettingsRepository
from butterbot.features.channels.rules import UnknownChannelType
from butterbot.features.channels.service import ChannelService
from tests.fakes import FakeChannel


@pytest.fixture
async def repo(db):
    return GuildSettingsRepository(db)


async def test_set_get_and_remove(repo):
    assert await repo.get(1, "mod_log_channel_id") is None
    await repo.set(1, "mod_log_channel_id", 55)
    await repo.set(1, "interest_channel_id", 66)
    assert await repo.get(1, "mod_log_channel_id") == 55
    assert (await repo.all(1))["interest_channel_id"] == 66
    assert await repo.remove(1, "mod_log_channel_id") is True
    assert await repo.remove(1, "mod_log_channel_id") is False
    assert await repo.get(1, "mod_log_channel_id") is None
    assert await repo.get(1, "interest_channel_id") == 66


async def test_all_lists_every_type_for_a_new_server(repo):
    settings = await repo.all(42)
    assert settings and all(v is None for v in settings.values())


async def test_unknown_type_is_refused(repo):
    with pytest.raises(UnknownChannelType):
        await repo.set(1, "guild_id; DROP TABLE guild_settings", 1)


def _http_error(cls):
    return cls(SimpleNamespace(status=403, reason="no"), "no")


async def test_broadcast_skips_servers_without_a_channel(repo):
    good, blocked = FakeChannel(), FakeChannel(fail=_http_error(discord.Forbidden))
    channels = {10: good, 20: blocked}

    async def fetch_channel(channel_id):
        return channels[channel_id]

    bot = SimpleNamespace(
        guilds=[SimpleNamespace(id=1), SimpleNamespace(id=2), SimpleNamespace(id=3)],
        fetch_channel=fetch_channel,
        get_channel=lambda channel_id: None,  # nothing cached
    )
    await repo.set(1, "patchnotes_channel_id", 10)
    await repo.set(2, "patchnotes_channel_id", 20)

    stats = await ChannelService(repo).broadcast(bot, "patchnotes_channel_id", "embed")
    assert (stats.sent, stats.forbidden, stats.no_channel) == (1, 1, 1)
    assert good.sent == [{"embed": "embed", "view": None}]


async def test_mod_log_needs_a_channel(repo):
    channel = FakeChannel()
    guild = SimpleNamespace(id=1, get_channel={7: channel}.get)
    service = ChannelService(repo)
    assert await service.mod_log(guild, "e") is False
    assert await service.mod_log(None, "e") is False
    await repo.set(1, "mod_log_channel_id", 7)
    assert await service.mod_log(guild, "e") is True
    assert channel.sent == [{"embed": "e"}]


async def test_channels_for_returns_the_ones_discord_cant_give(db):
    repo = GuildSettingsRepository(db)
    await repo.set(1, "backups_channel_id", 50)
    await repo.set(2, "backups_channel_id", 60)  # deleted since
    found = FakeChannel(50)

    async def fetch_channel(channel_id):
        raise discord.NotFound(SimpleNamespace(status=404, reason="gone"), "gone")

    bot = SimpleNamespace(get_channel={50: found}.get, fetch_channel=fetch_channel)
    channels, missing = await ChannelService(repo).channels_for(
        bot, "backups_channel_id"
    )
    assert (channels, missing) == ([found], [60])
