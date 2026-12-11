"""The mod log listeners: what each Discord event posts, and what's skipped."""

from datetime import UTC, datetime
from types import SimpleNamespace

import discord
import pytest

from butterbot.features.logs.cog import Logs
from tests.fakes import FakeBot, FakeUser

SERVER = SimpleNamespace(id=1, name="Nostromo", member_count=1234)
CHANNEL = SimpleNamespace(id=5, name="general", mention="<#5>")
CREATED = datetime(2026, 1, 1, tzinfo=UTC)


def member(user_id=7, bot=False):
    person = FakeUser(user_id, "Ripley")
    person.bot, person.guild, person.created_at = bot, SERVER, CREATED
    return person


def message(content="hello", author=None, attachments=(), guild=SERVER, msg_id=42):
    return SimpleNamespace(
        id=msg_id, content=content, author=author or member(), guild=guild,
        channel=CHANNEL, attachments=[SimpleNamespace(url=u) for u in attachments],
        stickers=[], created_at=CREATED, jump_url="https://discord.com/x",
    )  # fmt: skip


def role(name="Crew", **kw):
    values = dict(id=9, name=name, color=discord.Color.default(), hoist=False,
                  mentionable=False, permissions=discord.Permissions.none(),
                  guild=SERVER)  # fmt: skip
    return SimpleNamespace(**(values | kw))


@pytest.fixture
def logs(db, monkeypatch):
    cog = Logs(FakeBot(db))
    cog.posted = []

    async def mod_log(guild, embed):
        cog.posted.append(embed)

    monkeypatch.setattr(cog.channels, "mod_log", mod_log)
    return cog


def titles(cog) -> list[str]:
    return [e.title for e in cog.posted]


async def test_a_message_with_an_attachment_is_kept_for_its_delete_log(logs):
    sent = message("look", attachments=["https://cdn/x.png"])
    await logs.on_message(sent)
    assert (await logs.repo.get(42))["content"] == "look"

    await logs.on_message_edit(sent, message("look again"))
    await logs.on_message_delete(message("look again"))
    assert titles(logs) == ["📝 Message edited", "🗑️ Message deleted"]
    deleted = {f.name: f.value for f in logs.posted[1].fields}
    assert deleted["Content"] == "look again"
    assert deleted["📎 Attachments (1)"] == "https://cdn/x.png"


async def test_plain_messages_are_only_logged_to_the_file(logs):
    await logs.on_message(message("hi"))
    assert await logs.repo.get(42) is None and len(logs.cache) == 0


@pytest.mark.parametrize("event", ["bot", "dm"], ids=["from a bot", "in a DM"])
async def test_bots_and_dms_are_ignored(logs, event):
    sent = message(author=member(bot=True)) if event == "bot" else message(guild=None)
    await logs.on_message(sent)
    await logs.on_message_edit(sent, message("changed"))
    await logs.on_message_delete(sent)
    assert logs.posted == []


async def test_an_edit_that_only_changed_an_embed_isnt_logged(logs):
    await logs.on_message_edit(message("same"), message("same"))
    assert logs.posted == []


async def test_a_mod_log_failure_never_breaks_the_listener(logs, monkeypatch):
    async def broken(guild, embed):
        raise RuntimeError("channel gone")

    monkeypatch.setattr(logs.channels, "mod_log", broken)
    await logs.on_member_remove(member())  # logged, not raised


async def test_member_events(logs):
    await logs.on_member_join(member())
    await logs.on_member_remove(member())
    await logs.on_member_ban(SERVER, member())
    await logs.on_member_unban(SERVER, member())
    assert titles(logs) == [
        "📥 Member joined", "📤 Member left", "🔨 Member banned", "🛡️ Member unbanned",
    ]  # fmt: skip
    joined = {f.name: f.value for f in logs.posted[0].fields}
    assert joined["Members"] == "1,234"


async def test_role_events(logs):
    await logs.on_guild_role_create(role())
    await logs.on_guild_role_delete(role())
    await logs.on_guild_role_update(role(), role())  # nothing changed
    await logs.on_guild_role_update(
        role(),
        role("Officers", color=discord.Color.red(), hoist=True, mentionable=True,
             permissions=discord.Permissions(administrator=True)),
    )  # fmt: skip
    assert titles(logs) == ["➕ Role created", "➖ Role deleted", "✏️ Role updated"]
    changes = logs.posted[2].fields[0].value
    for line in ["**Name:**", "**Color:**", "Permissions", "Mentionable", "separately"]:
        assert line in changes


async def test_old_saved_messages_are_forgotten_daily(logs):
    await logs.on_message(message("old", attachments=["https://cdn/x.png"]))
    await logs.forget_old_messages.coro(logs)  # sent in January
    assert await logs.repo.get(42) is None
    logs.cog_unload()
    assert len(logs.cache) == 0
