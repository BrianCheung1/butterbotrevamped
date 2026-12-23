"""/mute and /unmute against a fake server: who can be muted, what Discord is
asked to do, and what the moderator sees."""

from datetime import timedelta
from types import SimpleNamespace

import discord
import pytest

from butterbot.core import checks
from butterbot.features.moderation.cog import Moderation
from butterbot.features.moderation.rules import DEFAULT_MUTE
from tests.fakes import FakeBot, FakeInteraction, http_error

SERVER_OWNER = 50


class Member:
    """A member with a top role (a plain number: higher outranks lower) that
    records the timeouts it's given, or raises `fail`."""

    def __init__(self, user_id: int, rank: int = 1) -> None:
        self.id = user_id
        self.name = self.display_name = f"user{user_id}"
        self.mention = f"<@{user_id}>"
        self.display_avatar = SimpleNamespace(url="https://example.com/a.png")
        self.top_role = rank
        self.timeouts: list[tuple] = []
        self.fail: Exception | None = None
        self.muted = True  # unmute needs someone muted

    def is_timed_out(self) -> bool:
        return self.muted

    async def timeout(self, length, reason=None) -> None:
        if self.fail:
            raise self.fail
        self.timeouts.append((length, reason))

    def __str__(self) -> str:
        return self.name


MOD = Member(10, rank=5)


@pytest.fixture
def cog(db):
    return Moderation(FakeBot(db))


def interaction(user=MOD, *members: Member) -> FakeInteraction:
    i = FakeInteraction(user)
    known = {m.id: m for m in (user, *members)}
    i.guild = SimpleNamespace(
        id=1, owner_id=SERVER_OWNER, get_member=lambda uid: known.get(uid)
    )
    i.client = SimpleNamespace(owner_id=None)
    return i


async def mute(cog, member, *args, user=MOD) -> FakeInteraction:
    await cog.mute.callback(cog, i := interaction(user, member), member, *args)
    return i


async def unmute(cog, member, *args, user=MOD) -> FakeInteraction:
    await cog.unmute.callback(cog, i := interaction(user, member), member, *args)
    return i


async def test_muting_times_the_member_out(cog):
    target = Member(20)
    i = await mute(cog, target, 30, "  spamming  ")
    assert target.timeouts == [(timedelta(minutes=30), "spamming")]
    [reply] = i.sent
    assert reply["ephemeral"] and reply["embed"].title == "🔇 Member muted"
    fields = {f.name: f.value for f in reply["embed"].fields}
    assert fields == {"Reason": "spamming", "By": MOD.mention}


async def test_no_duration_mutes_for_the_longest_discord_allows(cog):
    target = Member(20)
    await mute(cog, target)
    assert target.timeouts == [(DEFAULT_MUTE, "No reason provided")]


@pytest.mark.parametrize(
    "target, text",
    [
        (MOD, "yourself"),
        (Member(999), "the bot"),
        (Member(SERVER_OWNER), "the server owner"),
        (Member(20, rank=5), "same as or above yours"),
        (Member(20, rank=9), "same as or above yours"),
    ],
)
async def test_who_cant_be_muted(cog, target, text):
    target.timeouts.clear()
    [refusal] = (await mute(cog, target)).sent
    assert refusal["ephemeral"] and text in refusal["embed"].description
    assert target.timeouts == []


@pytest.mark.parametrize(
    "boss", [Member(SERVER_OWNER, rank=1), Member(checks.OWNER_ID, rank=1)]
)
async def test_the_server_and_bot_owner_outrank_everyone(cog, boss):
    target = Member(20, rank=9)
    await mute(cog, target, 5, user=boss)
    assert target.timeouts


async def test_a_member_above_the_bot_is_refused_privately(cog):
    target = Member(20)
    target.fail = http_error(kind=discord.Forbidden)
    [refusal] = (await mute(cog, target)).sent
    assert refusal["ephemeral"] and "permission to mute" in refusal["embed"].description


async def test_unmuting_removes_the_timeout(cog):
    target = Member(20)
    i = await unmute(cog, target, "appealed")
    assert target.timeouts == [(None, "appealed")]
    [reply] = i.sent
    assert reply["ephemeral"] and "can talk again" in reply["embed"].description


async def test_unmute_follows_the_same_rules(cog):
    [refusal] = (await unmute(cog, MOD)).sent
    assert "You can't unmute yourself." in refusal["embed"].description

    target = Member(20)
    target.fail = http_error(kind=discord.Forbidden)
    [refusal] = (await unmute(cog, target)).sent
    assert "permission to unmute" in refusal["embed"].description


async def test_unmuting_someone_who_isnt_muted_says_so(cog):
    target = Member(20)
    target.muted = False
    [refusal] = (await unmute(cog, target)).sent
    assert refusal["ephemeral"] and "isn't muted" in refusal["embed"].description
    assert target.timeouts == []


async def test_the_right_click_mute_form_mutes_like_the_command(cog):
    from tests.fakes import choose, fill, labels

    target = Member(20)
    opened = interaction(MOD, target)
    await cog.mute_menu(opened, target)
    form = opened.modals[0]
    assert list(labels(form)) == ["How long", "Reason"]
    assert [o.value for o in form.duration.options if o.default] == ["60"]
    choose(form, "duration", "1440")
    fill(form, "reason", "spam")
    await form.on_submit(sent := interaction(MOD, target))
    assert target.timeouts == [(timedelta(days=1), "spam")]
    assert sent.sent[0]["embed"].title == "🔇 Member muted"


async def test_the_right_click_mute_refuses_before_the_form(cog):
    opened = interaction(MOD, MOD)
    await cog.mute_menu(opened, MOD)  # themselves
    assert not opened.modals and "yourself" in opened.sent[0]["embed"].description
