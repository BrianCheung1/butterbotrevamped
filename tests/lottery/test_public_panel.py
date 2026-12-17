"""The public /lottery panel: what everyone sees, buttons that answer privately,
live updates, one panel per channel, and panels closing when idle."""

from datetime import timedelta

import pytest

from butterbot.features.lottery import cog as lottery_cog
from butterbot.features.lottery.views import LotteryPanel, PublicPanel, public_embed
from tests.fakes import (
    FakeChannel,
    FakeInteraction,
    FakeMessage,
    FakeUser,
    fill,
    labels,
)
from tests.lottery.conftest import DAY, public_panel


@pytest.fixture
async def setup(make_lottery):
    return await make_lottery()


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
    first = FakeInteraction(FakeUser(1), channel)
    await cog.lottery.callback(cog, first)
    [sent] = first.sent
    assert isinstance(sent["view"], PublicPanel) and "ephemeral" not in sent
    old = cog.live[5].message

    await cog.lottery.callback(cog, FakeInteraction(FakeUser(2), channel))
    assert old.deleted and cog.live[5].message is not old
    assert len(cog.live) == 1


async def test_buttons_answer_privately_and_update_public_panels(setup):
    cog, service, _ = setup
    channel = FakeChannel(5)
    await cog.lottery.callback(cog, FakeInteraction(FakeUser(1), channel))
    panel = cog.live[5].message

    press = FakeInteraction(FakeUser(2), channel)
    await public_panel(cog).act(press, buy=10)
    [reply] = press.sent
    assert reply["ephemeral"] and isinstance(reply["view"], LotteryPanel)
    assert reply["embed"].description.startswith("✅ You've bought **10**")
    assert (await service.status(2)).mine.paid == 10

    [edit] = panel.edits  # the public panel shows the purchase
    assert "Someone bought **10**" in fields(edit["embed"])["📣 Recent activity"]

    press = FakeInteraction(FakeUser(2), channel)
    await public_panel(cog).act(
        press, free=10
    )  # no saved free tickets: nothing changes
    assert press.sent[0]["embed"].description.startswith("❌")
    assert len(panel.edits) == 1


async def test_a_panel_from_before_a_restart_updates_again_when_used(setup):
    """A restart forgets which panels to update; their buttons still work.
    A click on one puts it back: it shows the change, then closes when idle."""
    cog, service, _ = setup
    channel = FakeChannel(5)
    cog.live = {}  # the restart
    panel = public_panel(cog)
    look = FakeInteraction(FakeUser(2), channel)
    look.message = old = FakeMessage(77)  # the panel posted before it
    assert await panel.interaction_check(look)  # any button, e.g. My tickets
    await panel.act(look)
    assert cog.live[5].message is old and old.edits == []  # nothing changed yet

    private = look.sent[0]["view"]  # buying from the private panel it opened
    await private.buy_one.callback(FakeInteraction(FakeUser(2)))
    assert (await service.status(2)).mine.paid == 1
    [edit] = old.edits
    assert "Someone bought **1**" in fields(edit["embed"])["📣 Recent activity"]


async def test_a_channels_newer_panel_keeps_its_place(setup):
    cog, _, _ = setup
    channel = FakeChannel(5)
    await cog.lottery.callback(cog, FakeInteraction(FakeUser(1), channel))
    newer = cog.live[5].message
    press = FakeInteraction(FakeUser(2), channel)
    press.message = FakeMessage(77)  # an older panel in the same channel
    panel = public_panel(cog)
    assert await panel.interaction_check(press)
    await panel.act(press, buy=1)
    assert cog.live[5].message is newer and len(newer.edits) == 1


async def test_the_private_panel_updates_public_panels_too(setup):
    cog, _, _ = setup
    channel = FakeChannel(5)
    await cog.lottery.callback(cog, FakeInteraction(FakeUser(1), channel))
    press = FakeInteraction(FakeUser(1), channel)
    await public_panel(cog).act(press)  # "My tickets"
    private = press.sent[0]["view"]

    click = FakeInteraction(FakeUser(1))
    await private.buy_one.callback(click)
    assert len(cog.live[5].message.edits) == 1


async def test_idle_panels_close_and_stop_updating(setup, monkeypatch):
    cog, _, _ = setup
    channel = FakeChannel(5)
    await cog.lottery.callback(cog, FakeInteraction(FakeUser(1), channel))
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


async def test_buy_from_the_public_panel_opens_a_form_with_your_limits(setup):
    cog, service, _ = setup
    await service.buy(1, 10)
    panel = public_panel(cog)
    await panel.buy_some.callback(opened := FakeInteraction(FakeUser(1)))
    [modal] = opened.modals
    [about] = labels(modal).values()
    assert about.startswith("You can buy 90 more today")
    fill(modal, "count", "4")
    await modal.on_submit(i := FakeInteraction(FakeUser(1)))
    [reply] = i.sent
    assert reply["ephemeral"]
    assert "You've bought **14** ticket(s)" in reply["embed"].description
