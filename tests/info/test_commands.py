"""/help, /invite and /bot-stats, run through the Info cog. (/ping is in
test_info.py.)"""

from datetime import UTC, datetime
from types import SimpleNamespace

import discord
import pytest

from butterbot.features.info.cog import Info
from butterbot.features.moderation.cog import Moderation
from tests.fakes import (
    FakeBot,
    FakeInteraction,
    FakeUser,
    items,
    layout_text,
    pick,
    press,
)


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
    assert "embed" not in reply  # a V2 screen
    view = reply["view"]
    assert layout_text(view).startswith("## 📖 Butterbot Help")
    await pick(view, "server", p := FakeInteraction())
    [edit] = p.edits
    assert edit["embed"] is None and edit["view"] is view
    assert "/mute" in layout_text(
        view
    ) and "Everything Butterbot can do" not in layout_text(view)
    menu = next(c for c in items(view) if isinstance(c, discord.ui.Select))
    assert [o.value for o in menu.options if o.default] == ["server"]

    assert not await view.interaction_check(other := FakeInteraction(FakeUser(999)))
    assert "aren't yours" in other.sent[0]["embed"].description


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
    view = reply["view"]
    assert "Overview" in layout_text(view).split("\n")[0]
    tabs = [b.label for b in items(view) if isinstance(b, discord.ui.Button)]
    tabs = [label for label in tabs if label not in ("Overview", "Refresh")]
    assert tabs
    for label in tabs:
        await press(view, label, p := FakeInteraction())
        assert p.edits, label

    # Refresh builds every page again (uptime and jobs go stale).
    old = view.pages
    await press(view, "Refresh", r := FakeInteraction())
    assert r.deferred and view.pages is not old


def test_invite_works_everywhere_like_help(info):
    """Anyone can get the link: in servers, in DMs, and from the user app."""
    for command in (info.invite, info.help_command):
        assert command.allowed_installs.guild and command.allowed_installs.user
        contexts = command.allowed_contexts
        assert contexts.guild and contexts.dm_channel and contexts.private_channel
