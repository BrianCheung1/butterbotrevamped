"""Channel settings and posting to them, against a real database and a fake bot."""

from types import SimpleNamespace

import discord
import pytest

from butterbot.features.channels import rules
from butterbot.features.channels.repository import GuildSettingsRepository
from butterbot.features.channels.rules import UnknownChannelType
from butterbot.features.channels.service import ChannelService
from tests.fakes import FakeChannel, http_error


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


async def test_broadcast_skips_servers_that_turned_the_event_off(repo):
    one, two = FakeChannel(), FakeChannel()
    channels = {10: one, 20: two}

    async def fetch_channel(channel_id):
        return channels[channel_id]

    bot = SimpleNamespace(
        guilds=[SimpleNamespace(id=1), SimpleNamespace(id=2)],
        fetch_channel=fetch_channel,
        get_channel=lambda channel_id: None,
    )
    service = ChannelService(repo)
    await repo.set(1, rules.LEADERBOARDS, 10)
    await repo.set(2, rules.LEADERBOARDS, 20)
    await service.set_events(2, rules.LEADERBOARDS, frozenset({rules.SERVER_BOARDS}))

    stats = await service.broadcast(
        bot, rules.LEADERBOARDS, "draw", event=rules.LOTTERY_DRAW
    )
    assert (stats.sent, stats.turned_off) == (1, 1)
    assert one.sent and two.sent == []
    assert await service.wants(2, rules.LEADERBOARDS, rules.SERVER_BOARDS)
    assert await service.wants(3, rules.LEADERBOARDS, rules.LOTTERY_DRAW)  # unset


async def test_only_types_with_events_have_an_events_column(repo):
    with pytest.raises(ValueError):
        await repo.set_events(1, "patchnotes_channel_id", None)
    assert rules.parse_events(None, rules.LEADERBOARD_EVENTS) == {
        "server",
        "valorant",
        "tft",
        "lottery",
    }
    assert rules.format_events({"lottery", "edits"}, rules.LEADERBOARD_EVENTS) == (
        "lottery"
    )


def not_found(code: int) -> discord.NotFound:
    """A 404 as Discord sends it, with its error code."""
    response = SimpleNamespace(status=404, reason="Not Found")
    return discord.NotFound(response, {"code": code, "message": "Not found"})


def mod_log_server(*channels, fetchable=(), code=10003):
    """A server whose cache holds `channels`; Discord also has `fetchable`
    (archived threads), and nothing else. `fetches` counts calls to Discord."""
    cached = {c.id: c for c in channels}
    extra = {c.id: c for c in fetchable}

    async def fetch_channel(channel_id):
        server.fetches += 1
        if channel_id in extra:
            return extra[channel_id]
        raise not_found(code)

    server = SimpleNamespace(
        id=1, get_channel_or_thread=cached.get, fetch_channel=fetch_channel, fetches=0
    )
    return server


async def test_mod_log_needs_a_channel(repo):
    channel = FakeChannel(7)
    guild = mod_log_server(channel)
    service = ChannelService(repo)
    assert await service.mod_log(guild, rules.EDITS, lambda: "e") is False
    assert await service.mod_log(None, rules.EDITS, lambda: "e") is False
    await repo.set(1, "mod_log_channel_id", 7)
    assert await service.mod_log(guild, rules.EDITS, lambda: "e") is True
    assert channel.sent == [{"embed": "e"}]
    assert await service.mod_log(guild, rules.EDITS, lambda: ("e", "links")) is True
    assert channel.sent[-1] == {"embed": "e", "view": "links"}  # buttons under it


async def test_mod_log_posts_only_the_chosen_events(repo):
    channel = FakeChannel(7)
    guild = mod_log_server(channel)
    service = ChannelService(repo)
    await repo.set(1, "mod_log_channel_id", 7)
    await repo.set_events(1, rules.MOD_LOG, rules.format_events({rules.EDITS}))
    assert await repo.mod_log(1) == (7, "edits")

    built = []

    async def join():  # slow work, such as the audit log, only runs when wanted
        built.append("join")
        return "join"

    assert await service.mod_log(guild, rules.JOINS, join) is False
    assert built == []
    assert await service.mod_log(guild, rules.EDITS, lambda: "edit") is True
    assert channel.sent == [{"embed": "edit"}]


async def test_mod_log_reopens_an_archived_thread(repo, monkeypatch):
    class Thread(FakeChannel):
        archived = True

        async def edit(self, **kwargs):
            edits.append(kwargs)

    monkeypatch.setattr(discord, "Thread", Thread)
    thread, edits = Thread(8), []
    service = ChannelService(repo)
    await repo.set(1, "mod_log_channel_id", 8)
    server = mod_log_server(fetchable=[thread])
    assert await service.mod_log(server, rules.BANS, lambda: "e")
    assert edits == [{"archived": False}]
    assert thread.sent == [{"embed": "e"}]


async def test_a_deleted_mod_log_asks_discord_only_once(repo):
    service = ChannelService(repo)
    await repo.set(1, "mod_log_channel_id", 8)
    server = mod_log_server()
    for _ in range(3):
        assert await service.mod_log(server, rules.EDITS, lambda: "e") is False
    assert server.fetches == 1

    await repo.set(1, "mod_log_channel_id", 9)  # connected again elsewhere
    await service.mod_log(server, rules.EDITS, lambda: "e")
    assert server.fetches == 2


async def test_a_404_that_isnt_a_deleted_channel_keeps_trying(repo):
    service = ChannelService(repo)
    await repo.set(1, "mod_log_channel_id", 8)
    server = mod_log_server(code=50001)  # e.g. a private thread it can't see
    for _ in range(2):
        assert await service.mod_log(server, rules.EDITS, lambda: "e") is False
    assert server.fetches == 2 and service.gone == set()


def test_events_saved_as_text_and_all_by_default():
    assert rules.parse_events(None) == rules.ALL_EVENTS
    assert rules.format_events(rules.ALL_EVENTS) is None
    assert rules.format_events({rules.DELETES, rules.EDITS}) == "edits,deletes"
    assert rules.parse_events("edits,deletes,gone") == {rules.EDITS, rules.DELETES}
    assert rules.parse_events(rules.format_events(set())) == frozenset()
    assert rules.events_summary(rules.ALL_EVENTS) == "All events"
    assert rules.events_summary(frozenset({rules.EDITS})) == "Edited messages"
    assert "nothing is posted" in rules.events_summary(frozenset())


async def test_channels_for_returns_the_ones_discord_cant_give(db):
    repo = GuildSettingsRepository(db)
    await repo.set(1, "backups_channel_id", 50)
    await repo.set(2, "backups_channel_id", 60)  # deleted since
    found = FakeChannel(50)

    async def fetch_channel(channel_id):
        raise http_error("gone", 404, discord.NotFound)

    bot = SimpleNamespace(get_channel={50: found}.get, fetch_channel=fetch_channel)
    channels, missing = await ChannelService(repo).channels_for(
        bot, "backups_channel_id"
    )
    assert (channels, missing) == ([found], [60])
