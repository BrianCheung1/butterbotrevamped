"""The public /lottery panel: what everyone sees, buttons that answer privately,
live updates for good (kept over restarts), one panel per channel."""

import asyncio
from datetime import timedelta

import pytest

from butterbot.core.replies import NO_PINGS
from butterbot.features.lottery import cog as lottery_cog
from butterbot.features.lottery.views import LotteryPanel, PublicPanel, public_card
from tests.fakes import (
    FakeChannel,
    FakeInteraction,
    FakeMessage,
    FakeUser,
    fill,
    labels,
    layout_text,
    press,
)
from tests.lottery.conftest import DAY, public_panel


@pytest.fixture
async def setup(make_lottery):
    return await make_lottery()


def shown(edit: dict) -> str:
    """What a public panel edit shows (always V2, never an embed, and never a
    ping for the winners it names)."""
    assert edit["embed"] is None
    assert edit["allowed_mentions"] is NO_PINGS
    return layout_text(edit["view"])


async def test_activity_shows_who_bought_and_used_free_tickets(setup):
    _, service, now = setup
    await service.buy(1, 10)
    await service.daily_ticket(2)
    now[0] = DAY + timedelta(minutes=5)
    await service.use_free(2, 1)
    activity = await service.activity()
    assert [(a.user_id, a.paid, a.free) for a in activity] == [(2, 0, 1), (1, 10, 0)]

    card = layout_text(public_card(await service.status(0), activity))
    recent = card.split("**📣 Recent activity**\n")[1].split("\n")
    assert recent[0].startswith("🎫 Someone used **1 free ticket**")
    assert recent[1].startswith("🎟️ Someone bought **10 tickets**")
    assert "<@" not in card  # nobody is named
    assert "**💎 Jackpot $255,000**" in card
    # The ticket counts agree: 10 bought (in the jackpot) + 1 free = 11.
    assert "+ $5,000 from 10 bought tickets tonight" in card
    assert "**🎟️ Tonight** 11 tickets (1 free) from 2 players" in card
    assert card.endswith("-# Updates live as people buy")


async def test_empty_activity_and_closed_footer(setup):
    _, service, _ = setup
    card = layout_text(public_card(await service.status(0), [], closed=True))
    assert "Be the first!" in card
    assert "Run /lottery for the latest" in card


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

    click = FakeInteraction(FakeUser(2), channel)
    await public_panel(cog).act(click, buy=10)
    [reply] = click.sent
    assert reply["ephemeral"] and isinstance(reply["view"], LotteryPanel)
    assert "✅ You've bought **10 tickets**" in layout_text(reply["view"])
    assert (await service.status(2)).mine.paid == 10

    [edit] = panel.edits  # the public panel shows the purchase
    assert "Someone bought **10 tickets**" in shown(edit)

    click = FakeInteraction(FakeUser(2), channel)
    await public_panel(cog).act(
        click, free=10
    )  # no saved free tickets: nothing changes
    assert "❌" in layout_text(click.sent[0]["view"])
    assert len(panel.edits) == 1


async def test_a_panel_from_before_a_restart_updates_again_when_used(setup):
    """A restart forgets which panels to update; their buttons still work.
    A click on one puts it back: it shows the change at once."""
    cog, service, _ = setup
    channel = FakeChannel(5)
    cog.live = {}  # the restart
    panel = public_panel(cog)
    look = FakeInteraction(FakeUser(2), channel)
    look.message = old = FakeMessage(77)  # the panel posted before it
    await service.buy(1, 1)  # a change it hasn't shown
    assert await panel.interaction_check(look)  # any button, e.g. My tickets
    await panel.act(look)
    await asyncio.gather(*cog._tasks)  # the redraw runs beside the answer
    assert cog.live[5].message is old
    [redrawn] = old.edits  # its old numbers replaced at once
    assert "Someone bought **1 ticket**" in shown(redrawn)

    private = look.sent[0]["view"]  # buying from the private panel it opened
    await press(private, "Buy 1 · $1,000", FakeInteraction(FakeUser(2)))
    assert (await service.status(2)).mine.paid == 1
    assert len(old.edits) == 2


class SlowMessage(FakeMessage):
    """A panel whose first edit waits until `go` is set, like a slow request."""

    def __init__(self, message_id: int = 1) -> None:
        super().__init__(message_id)
        self.go = asyncio.Event()

    async def edit(self, **kwargs) -> None:
        if not self.edits:
            await self.go.wait()
        await super().edit(**kwargs)


async def test_a_slow_redraw_never_leaves_older_numbers(setup):
    """Buys during a redraw make it go round again with fresh numbers, so the
    panel ends on the newest ones, with one edit per round, not per buy."""
    cog, service, _ = setup
    await cog.lottery.callback(cog, FakeInteraction(FakeUser(1), FakeChannel(5)))
    cog.live[5].message = slow = SlowMessage(77)

    first = asyncio.create_task(cog.refresh())  # reads the numbers, then waits
    await asyncio.sleep(0.05)
    for _ in range(3):  # buys while it waits: each asks for a redraw
        await service.buy(2, 1)
        await cog.refresh()
    slow.go.set()
    await first
    assert len(slow.edits) == 2  # the slow round, then one with every buy
    assert "Someone bought **1 ticket**" not in shown(slow.edits[0])
    assert "3 tickets" in shown(slow.edits[-1])


async def test_a_channels_newer_panel_keeps_its_place(setup):
    cog, _, _ = setup
    channel = FakeChannel(5)
    await cog.lottery.callback(cog, FakeInteraction(FakeUser(1), channel))
    newer = cog.live[5].message
    click = FakeInteraction(FakeUser(2), channel)
    click.message = FakeMessage(77)  # an older panel in the same channel
    panel = public_panel(cog)
    assert await panel.interaction_check(click)
    await panel.act(click, buy=1)
    assert cog.live[5].message is newer and len(newer.edits) == 1


async def test_the_private_panel_updates_public_panels_too(setup):
    cog, _, _ = setup
    channel = FakeChannel(5)
    await cog.lottery.callback(cog, FakeInteraction(FakeUser(1), channel))
    click = FakeInteraction(FakeUser(1), channel)
    await public_panel(cog).act(click)  # "My tickets"
    private = click.sent[0]["view"]

    await press(private, "Buy 1 · $1,000", FakeInteraction(FakeUser(1)))
    assert len(cog.live[5].message.edits) == 1


async def test_panels_stay_live_and_are_kept_over_a_restart(
    setup, tmp_path, monkeypatch
):
    from butterbot.core import cache

    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    cog, service, _ = setup
    await cog.lottery.callback(cog, FakeInteraction(FakeUser(1), FakeChannel(5)))
    posted = cog.live[5].message.id
    assert await cache.kept(lottery_cog.KEPT) == {"5": posted}

    cog.live = {}  # the restart
    channels = {}

    def partial(channel_id):
        return channels.setdefault(channel_id, FakeChannel(channel_id))

    cog.bot.get_partial_messageable = partial
    await cog.restore()
    await service.buy(2, 1)
    await cog.refresh()  # no click needed: it's live again
    [edit] = channels[5].get_partial_message(posted).edits
    assert "Someone bought **1 ticket**" in shown(edit)


async def test_past_the_limit_the_oldest_panel_freezes(setup, monkeypatch):
    monkeypatch.setattr(lottery_cog, "LIVE_LIMIT", 2)
    cog, _, _ = setup
    for channel_id in (5, 6, 7):
        await cog.lottery.callback(
            cog, FakeInteraction(FakeUser(1), FakeChannel(channel_id))
        )
        if channel_id == 5:
            frozen = cog.live[5].message
    assert list(cog.live) == [6, 7]
    [freeze] = frozen.edits
    assert freeze["allowed_mentions"] is NO_PINGS


async def test_a_deleted_panel_is_forgotten_for_the_next_start(
    setup, tmp_path, monkeypatch
):
    from butterbot.core import cache

    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    cog, _, _ = setup
    await cog.lottery.callback(cog, FakeInteraction(FakeUser(1), FakeChannel(5)))

    class Gone(FakeMessage):
        async def edit(self, **kwargs):
            import discord

            from tests.fakes import http_error

            raise http_error("Unknown Message", 404, discord.NotFound)

    cog.live[5].message = Gone(1)
    await cog.refresh()
    assert cog.live == {} and await cache.kept(lottery_cog.KEPT) == {}


async def test_buy_from_the_public_panel_opens_a_form_with_your_limits(setup):
    cog, service, _ = setup
    await service.buy(1, 10)
    panel = public_panel(cog)
    await press(panel, "Buy amount…", opened := FakeInteraction(FakeUser(1)))
    [modal] = opened.modals
    [about] = labels(modal).values()
    assert about.startswith("You can buy 90 more today")
    fill(modal, "count", "4")
    await modal.on_submit(i := FakeInteraction(FakeUser(1)))
    [reply] = i.sent
    assert reply["ephemeral"]
    assert "You've bought **14 tickets**" in layout_text(reply["view"])


async def test_use_free_tickets_asks_how_many_when_there_is_a_choice(setup):
    cog, service, now = setup
    channel = FakeChannel(5)
    await cog.lottery.callback(cog, FakeInteraction(FakeUser(1), channel))
    none = FakeInteraction(FakeUser(2), channel)
    await public_panel(cog).use_some(none)  # nothing saved: told so, no form
    assert none.modals == [] and "❌" in layout_text(none.sent[0]["view"])
    for day in range(3):
        now[0] = DAY + timedelta(days=day)
        await service.daily_ticket(2)
    click = FakeInteraction(FakeUser(2), channel)
    await public_panel(cog).use_some(click)
    [form] = click.modals
    assert form.count.default == "3"
