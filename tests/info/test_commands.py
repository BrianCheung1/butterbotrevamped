"""/help, /invite and /bot-stats, run through the Info cog. (/ping is in
test_info.py.)"""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from butterbot.features.info.cog import Info
from butterbot.features.moderation.cog import Moderation
from tests.fakes import FakeBot, FakeInteraction, pick, press


@pytest.fixture
def info(db):
    bot = FakeBot(db)
    info, moderation = Info(bot), Moderation(bot)
    commands = [*info.walk_app_commands(), *moderation.walk_app_commands()]
    bot.tree = SimpleNamespace(walk_commands=lambda: iter(commands))
    return info


async def test_help_opens_on_the_overview_and_shows_a_category(info):
    await info.help_command.callback(info, i := FakeInteraction())
    [reply] = i.sent
    assert reply["embed"].title == "📖 Butterbot Help"
    await pick(reply["view"], "moderation", p := FakeInteraction())
    assert "/mute" in str(p.edits[0]["embed"].to_dict())


async def test_invite_links_to_the_bots_own_id(info):
    async def application_info():
        return SimpleNamespace(id=1234)

    info.bot.application_info = application_info
    await info.invite.callback(info, i := FakeInteraction())
    assert "client_id=1234" in i.sent[0]["embed"].description


async def test_bot_stats_has_a_tab_for_each_page(info):
    bot = info.bot
    bot.user.created_at = datetime(2024, 1, 1, tzinfo=UTC)
    bot.start_time = datetime(2026, 1, 1, tzinfo=UTC)
    bot.latency, bot.shard_count = 0.042, None
    bot.users, bot.emojis, bot.voice_clients = [], [], []
    bot.cogs, bot.get_cog = {"Info": info}, lambda name: None
    await info.stats.callback(info, i := FakeInteraction())
    [reply] = i.followups
    assert "Overview" in reply["embed"].title
    view = reply["view"]
    tabs = [b.label for b in view.children if not b.disabled]
    assert tabs
    for label in tabs:
        await press(view, label, p := FakeInteraction())
        assert p.edits, label
