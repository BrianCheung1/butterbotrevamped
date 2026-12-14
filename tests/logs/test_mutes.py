"""Mutes and unmutes reach the mod log, with who did it and why when the audit
log says, whether they came from /mute or from Discord's own Timeout."""

from datetime import timedelta
from types import SimpleNamespace

import discord
import pytest

from butterbot.core.clock import utcnow
from butterbot.features.logs import cog as logs_cog
from butterbot.features.logs import rules
from butterbot.features.logs.cog import Logs
from tests.fakes import FakeBot, FakeUser

MOD = FakeUser(7, "Mod")


# ---------------- Which changes count ----------------


def test_timeout_change():
    now = utcnow()
    later, earlier = now + timedelta(hours=1), now - timedelta(hours=1)
    assert rules.timeout_change(None, later, now) == rules.MUTED
    assert rules.timeout_change(later, later + timedelta(hours=1), now) == rules.MUTED
    assert rules.timeout_change(later, None, now) == rules.UNMUTED
    assert rules.timeout_change(later, earlier, now) == rules.UNMUTED
    assert rules.timeout_change(later, later, now) is None  # nickname, roles...
    assert rules.timeout_change(None, None, now) is None
    assert rules.timeout_change(earlier, None, now) is None  # long over anyway


# ---------------- The listener ----------------


class Guild:
    """A server whose audit log holds `entries`, or refuses to show it."""

    def __init__(self, entries=(), forbidden=False) -> None:
        self.id = 1
        self.entries = list(entries)
        self.forbidden = forbidden

    async def audit_logs(self, limit, action):
        assert action is discord.AuditLogAction.member_update
        if self.forbidden:
            raise discord.Forbidden(SimpleNamespace(status=403, reason=""), "no")
        for entry in self.entries[:limit]:
            yield entry


def member(guild, until=None, member_id=2):
    return SimpleNamespace(
        id=member_id,
        mention=f"<@{member_id}>",
        display_name="Target",
        display_avatar=SimpleNamespace(url="https://example.com/a.png"),
        guild=guild,
        timed_out_until=until,
    )


def entry(target_id=2, reason="Spamming", ago=timedelta(seconds=2), timeout=True):
    after = SimpleNamespace(timed_out_until=None) if timeout else SimpleNamespace()
    return SimpleNamespace(
        target=SimpleNamespace(id=target_id),
        user=MOD,
        reason=reason,
        created_at=utcnow() - ago,
        after=after,
    )


@pytest.fixture
def cog(db, monkeypatch):
    monkeypatch.setattr(logs_cog, "AUDIT_LOG_DELAY", 0)
    bot = FakeBot(db)
    cog = Logs(bot)
    cog.posted = []

    async def mod_log(guild, event, build):
        cog.posted.append(await build())
        return True

    monkeypatch.setattr(bot.channels, "mod_log", mod_log)
    return cog


def fields(embed) -> dict[str, str]:
    return {f.name: f.value for f in embed.fields}


async def test_a_mute_is_logged_with_who_and_why(cog):
    guild = Guild([entry(target_id=99), entry()])  # someone else's first
    until = utcnow() + timedelta(hours=1)
    await cog.on_member_update(member(guild), member(guild, until))
    [embed] = cog.posted
    assert embed.title == "🔇 Member muted"
    assert fields(embed) == {"By": MOD.mention, "Reason": "Spamming"}


async def test_an_unmute_is_logged(cog):
    guild = Guild([entry(reason=None)])
    until = utcnow() + timedelta(hours=1)
    await cog.on_member_update(member(guild, until), member(guild))
    [embed] = cog.posted
    assert embed.title == "🔊 Member unmuted"
    assert fields(embed)["Reason"] == "No reason given"


async def test_without_the_audit_log_the_mute_is_still_logged(cog):
    guild = Guild(forbidden=True)
    await cog.on_member_update(
        member(guild), member(guild, utcnow() + timedelta(minutes=5))
    )
    [embed] = cog.posted
    assert "View Audit Log" in fields(embed)["By"]


async def test_old_or_unrelated_audit_entries_are_ignored(cog):
    guild = Guild([entry(ago=timedelta(minutes=5)), entry(timeout=False)])
    await cog.on_member_update(
        member(guild), member(guild, utcnow() + timedelta(minutes=5))
    )
    [embed] = cog.posted
    assert "View Audit Log" in fields(embed)["By"]  # nobody we can name


async def test_other_member_changes_post_nothing(cog):
    guild = Guild([entry()])
    await cog.on_member_update(member(guild), member(guild))
    assert cog.posted == []
