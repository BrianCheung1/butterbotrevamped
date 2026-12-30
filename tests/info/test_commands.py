"""/help and /invite, run through the Info cog. (/ping is in
test_info.py.)"""

from types import SimpleNamespace

import discord
import pytest

from butterbot.core import lasting
from butterbot.features.info.cog import Info
from butterbot.features.moderation.cog import Moderation
from tests.fakes import (
    FakeBot,
    FakeInteraction,
    FakeUser,
    items,
    layout_text,
    pick,
    redrawn,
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
    await info.cog_load()  # its menu is lasting: registered at startup
    await pick(view, "server", p := FakeInteraction())
    [edit] = p.original_edits
    assert edit["embed"] is None
    view = redrawn(p)
    text = layout_text(view)
    assert "/mute" in text and "Everything Butterbot can do" not in text
    menu = next(c.item for c in items(view) if isinstance(c, lasting.Choose))
    assert [o.value for o in menu.options if o.default] == ["server"]

    await pick(view, "bot", other := FakeInteraction(FakeUser(999)))
    assert not other.original_edits  # the owner's /help stays as it is
    [copy] = other.followups  # theirs, privately, on the section they picked
    assert copy["ephemeral"] and "Everything Butterbot can do" not in layout_text(
        copy["view"]
    )


async def test_invite_links_to_the_bots_own_id(info):
    async def application_info():
        return SimpleNamespace(id=1234)

    info.bot.application_info = application_info
    await info.invite.callback(info, i := FakeInteraction())
    view = i.sent[0]["view"]
    assert "Invite Butterbot" in layout_text(view)
    link = next(c for c in items(view) if isinstance(c, discord.ui.Button))
    assert (
        link.label == "Add to server"
        and not link.disabled
        and "client_id=1234" in link.url
    )
    assert "embed" not in i.sent[0] or i.sent[0]["embed"] is None


def test_invite_works_everywhere_like_help(info):
    """Anyone can get the link: in servers, in DMs, and from the user app."""
    for command in (info.invite, info.help_command):
        assert command.allowed_installs.guild and command.allowed_installs.user
        contexts = command.allowed_contexts
        assert contexts.guild and contexts.dm_channel and contexts.private_channel
