"""The mod log listeners: what each Discord event posts, and what's skipped."""

import inspect
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import discord
import pytest

from butterbot.core.clock import utcnow
from butterbot.features.channels import rules as events
from butterbot.features.logs import cog as logs_cog
from butterbot.features.logs.cog import Logs
from tests.fakes import FakeBot, FakeUser


class Server(SimpleNamespace):
    """A server whose audit log holds `entries` (action, target id, user, how long
    ago), or
    refuses to show it."""

    entries: list = []
    forbidden = False

    async def audit_logs(self, limit, action):
        if self.forbidden:
            raise discord.Forbidden(SimpleNamespace(status=403, reason=""), "no")
        for kind, target_id, user, ago in self.entries[:limit]:
            if kind is action:
                yield SimpleNamespace(
                    action=kind, target=SimpleNamespace(id=target_id), user=user,
                    reason=None, created_at=utcnow() - ago,
                )  # fmt: skip


SERVER = Server(id=1, name="Nostromo", member_count=1234)
MOD = FakeUser(3, "Dallas")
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


def role(name="Crew", guild=SERVER, **kw):
    values = dict(id=9, name=name, mention="<@&9>", color=discord.Color.default(),
                  hoist=False, mentionable=False, permissions=discord.Permissions.none(),
                  guild=guild)  # fmt: skip
    return SimpleNamespace(**(values | kw))


def fields(embed) -> dict[str, str]:
    return {f.name: f.value for f in embed.fields}


@pytest.fixture
def logs(db, monkeypatch):
    monkeypatch.setattr(logs_cog, "AUDIT_LOG_DELAY", 0)
    cog = Logs(FakeBot(db))
    cog.posted = []

    cog.events = []  # the event of each post
    cog.views = []  # the link buttons under each post (None: none)
    cog.wanted = None  # the events the server logs; None: all

    async def mod_log(guild, event, build):  # as ChannelService.mod_log
        if cog.wanted is not None and event not in cog.wanted:
            return False
        post = build()
        post = await post if inspect.isawaitable(post) else post
        embed, view = post if isinstance(post, tuple) else (post, None)
        cog.posted.append(embed)
        cog.views.append(view)
        cog.events.append(event)
        return True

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
    [jump] = logs.views[0].children  # a button, not a link in the text
    assert jump.label == "Jump to message" and jump.url == "https://discord.com/x"
    assert "](" not in logs.posted[0].description and logs.views[1] is None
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
    async def broken(guild, event, build):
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


async def test_role_logs_show_the_role_and_who_did_it(logs):
    Action = discord.AuditLogAction
    recent = timedelta(seconds=2)
    server = Server(id=1, entries=[
        (Action.role_create, 9, MOD, recent),
        (Action.role_update, 9, MOD, recent),
        (Action.role_delete, 9, MOD, recent),
    ])  # fmt: skip
    await logs.on_guild_role_create(role("new role", guild=server))
    await logs.on_guild_role_update(
        role("new role", guild=server), role("Officers", guild=server)
    )
    await logs.on_guild_role_delete(role("Officers", guild=server))

    created, updated, deleted = logs.posted
    assert created.description == "<@&9> was created."  # shows the current name
    assert fields(created) == {"Name when created": "`new role`", "By": MOD.mention}
    assert created.footer.text == "Role ID: 9"
    assert updated.description == "<@&9> was updated."
    assert fields(updated)["By"] == MOD.mention
    assert deleted.description == "Role **Officers** was deleted."
    assert fields(deleted)["By"] == MOD.mention


@pytest.mark.parametrize(
    "server",
    [
        Server(id=1, forbidden=True),
        Server(id=1, entries=[(discord.AuditLogAction.role_create, 9, MOD,
                               timedelta(minutes=5))]),  # too old
        Server(id=1, entries=[(discord.AuditLogAction.role_create, 8, MOD,
                               timedelta(seconds=2))]),  # another role
    ],
    ids=["no audit log permission", "old entry", "another role"],
)  # fmt: skip
async def test_a_role_log_without_a_matching_audit_entry_says_who_is_unknown(
    logs, server
):
    await logs.on_guild_role_create(role(guild=server))
    assert fields(logs.posted[0])["By"].startswith("Unknown")


async def test_each_post_says_which_event_it_is(logs):
    await logs.on_member_join(member())
    await logs.on_member_remove(member())
    await logs.on_member_ban(SERVER, member())
    await logs.on_member_unban(SERVER, member())
    await logs.on_message_edit(message("a"), message("b"))
    await logs.on_message_delete(message())
    await logs.on_guild_role_create(role())
    assert logs.events == [
        events.JOINS, events.LEAVES, events.BANS, events.BANS,
        events.EDITS, events.DELETES, events.ROLES,
    ]  # fmt: skip


async def test_events_a_server_turned_off_skip_the_audit_log(logs):
    class NoAuditLog(Server):
        async def audit_logs(self, limit, action):
            raise AssertionError("read the audit log for an event that's off")
            yield

    server = NoAuditLog(id=1)
    logs.wanted = {events.EDITS}
    await logs.on_guild_role_create(role(guild=server))
    await logs.on_guild_role_delete(role(guild=server))
    await logs.on_guild_role_update(role(guild=server), role("New", guild=server))
    assert logs.posted == []


async def test_old_saved_messages_are_forgotten_daily(logs):
    await logs.on_message(message("old", attachments=["https://cdn/x.png"]))
    await logs.forget_old_messages.coro(logs)  # sent in January
    assert await logs.repo.get(42) is None
    logs.cog_unload()
    assert len(logs.cache) == 0
