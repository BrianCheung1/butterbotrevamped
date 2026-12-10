"""The public /lottery panel: what everyone sees, buttons that answer privately,
live updates, one panel per channel, and panels closing when idle."""

import random
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.lottery import cog as lottery_cog
from butterbot.features.lottery.cog import Lottery, LotteryPanel, PublicPanel
from butterbot.features.lottery.repository import LotteryRepository
from butterbot.features.lottery.service import LotteryService
from butterbot.features.lottery.views import public_embed

DAY = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)


def user(user_id: int):
    return SimpleNamespace(
        id=user_id,
        display_name=f"Player{user_id}",
        display_avatar=SimpleNamespace(url="https://x"),
    )


class FakeMessage:
    def __init__(self, message_id: int):
        self.id = message_id
        self.edits = []
        self.deleted = False

    async def edit(self, **kwargs):
        self.edits.append(kwargs)

    async def delete(self):
        self.deleted = True


class FakeChannel:
    def __init__(self, channel_id: int):
        self.id = channel_id
        self.messages = {}

    def get_partial_message(self, message_id: int):
        return self.messages.setdefault(message_id, FakeMessage(message_id))


class FakeInteraction:
    next_id = 100

    def __init__(self, who, channel):
        self.user = who
        self.channel = channel
        self.channel_id = channel.id
        self.sent = []
        self.response = SimpleNamespace(send_message=self._send)

    async def _send(self, **kwargs):
        self.sent.append(kwargs)

    async def original_response(self):
        FakeInteraction.next_id += 1
        return SimpleNamespace(id=FakeInteraction.next_id)


@pytest.fixture
async def setup(db):
    economy = EconomyRepository(db)
    now = [DAY]
    service = LotteryService(
        LotteryRepository(db, economy), random.Random(0), lambda: now[0]
    )
    for user_id in (1, 2):
        await economy.set_wallet(user_id, 200_000)
    bot = SimpleNamespace(lottery=service, active_blackjack_players=set())
    return Lottery(bot), service, now


def fields(embed):
    return {f.name: f.value for f in embed.fields}


async def test_activity_shows_who_bought_and_used_free_tickets(setup):
    _, service, now = setup
    await service.buy(1, 10)
    await service.daily_ticket(2)
    now[0] = DAY + timedelta(minutes=5)
    await service.use_free(2, 1)
    activity = await service.activity()
    assert [(a.user_id, a.paid, a.free) for a in activity] == [(2, 0, 1), (1, 10, 0)]

    embed = public_embed(await service.status(0), activity)
    recent = fields(embed)["📣 Recent activity"].split("\n")
    assert recent[0].startswith("🎫 Someone used **1** free ticket(s)")
    assert recent[1].startswith("🎟️ Someone bought **10** ticket(s)")
    assert "<@" not in fields(embed)["📣 Recent activity"]  # nobody is named
    assert fields(embed)["💎 Jackpot"].startswith("**$55,000**")
    assert "11 ticket(s) from 2 player(s)" in fields(embed)["🎟️ Tonight"]
    assert embed.footer.text == "Updates live as people buy"


async def test_empty_activity_and_closed_footer(setup):
    _, service, _ = setup
    embed = public_embed(await service.status(0), [], closed=True)
    assert "Be the first!" in fields(embed)["📣 Recent activity"]
    assert "Run /lottery for the latest" in embed.footer.text


async def test_the_command_posts_a_public_panel_and_replaces_the_old_one(setup):
    cog, _, _ = setup
    channel = FakeChannel(5)
    first = FakeInteraction(user(1), channel)
    await cog.lottery.callback(cog, first)
    [sent] = first.sent
    assert isinstance(sent["view"], PublicPanel) and "ephemeral" not in sent
    old = cog.live[5].message

    await cog.lottery.callback(cog, FakeInteraction(user(2), channel))
    assert old.deleted and cog.live[5].message is not old
    assert len(cog.live) == 1


async def test_buttons_answer_privately_and_update_public_panels(setup):
    cog, service, _ = setup
    channel = FakeChannel(5)
    await cog.lottery.callback(cog, FakeInteraction(user(1), channel))
    panel = cog.live[5].message

    press = FakeInteraction(user(2), channel)
    await cog.act(press, buy=10)
    [reply] = press.sent
    assert reply["ephemeral"] and isinstance(reply["view"], LotteryPanel)
    assert reply["embed"].description.startswith("✅ You've bought **10**")
    assert (await service.status(2)).mine.paid == 10

    [edit] = panel.edits  # the public panel shows the purchase
    assert "Someone bought **10**" in fields(edit["embed"])["📣 Recent activity"]

    press = FakeInteraction(user(2), channel)
    await cog.act(press, free=10)  # no saved free tickets: nothing changes
    assert press.sent[0]["embed"].description.startswith("❌")
    assert len(panel.edits) == 1


async def test_the_private_panel_updates_public_panels_too(setup):
    cog, _, _ = setup
    channel = FakeChannel(5)
    await cog.lottery.callback(cog, FakeInteraction(user(1), channel))
    press = FakeInteraction(user(1), channel)
    await cog.act(press)  # "My tickets"
    private = press.sent[0]["view"]

    click = SimpleNamespace(
        user=user(1), response=SimpleNamespace(edit_message=_ignore)
    )
    await private.buy_one.callback(click)
    assert len(cog.live[5].message.edits) == 1


async def _ignore(**kwargs):
    pass


async def test_idle_panels_close_and_stop_updating(setup, monkeypatch):
    cog, _, _ = setup
    channel = FakeChannel(5)
    await cog.lottery.callback(cog, FakeInteraction(user(1), channel))
    panel = cog.live[5].message

    later = cog.last_change + timedelta(minutes=10)
    monkeypatch.setattr(lottery_cog, "utcnow", lambda: later)
    await cog.close_idle_panels.coro(cog)
    assert cog.live  # still within 15 minutes

    later += timedelta(minutes=6)
    await cog.close_idle_panels.coro(cog)
    assert not cog.live
    [edit] = panel.edits
    assert edit["view"] is None
    assert "stopped updating" in edit["embed"].footer.text
