"""/heist end to end: start a lobby, join through the button and bet box, and
the countdown settling (or, if the bot stops, refunding) every bet."""

import asyncio

import discord
import pytest

from butterbot.features.heist.cog import HeistCog
from butterbot.features.heist.views import HeistBetModal, HeistView
from tests.fakes import (
    FakeBot,
    FakeInteraction,
    FakeUser,
    assert_books_balance,
    fill,
    labels,
    layout_text,
    press,
)

CREW = [FakeUser(1, "Boss"), FakeUser(2, "Driver"), FakeUser(3, "Safecracker")]


@pytest.fixture
async def bot(db):
    bot = FakeBot(db)
    for user in CREW:
        await bot.economy.repo.set_wallet(user.id, 50_000)
    return bot


@pytest.fixture
async def cog(bot):
    cog = HeistCog(bot)
    yield cog
    cog.cog_unload()  # stop any countdown a test left running
    await asyncio.gather(*cog.tasks, return_exceptions=True)


async def start(cog, monkeypatch) -> tuple[HeistView, asyncio.Event, asyncio.Task]:
    """Open a lobby whose countdown ends when the test opens the gate."""
    gate = asyncio.Event()
    monkeypatch.setattr(cog, "_countdown", gate.wait)
    await cog.heist.callback(cog, i := FakeInteraction(CREW[0]))
    [lobby] = i.sent
    assert not lobby.get("ephemeral")  # everyone can see and join
    [task] = cog.tasks
    return lobby["view"], gate, task


async def join(view: HeistView, user, bet: str) -> FakeInteraction:
    await press(view, "Join heist", i := FakeInteraction(user))
    if not i.modals:
        return i  # refused before the bet box
    modal: HeistBetModal = i.modals[0]
    fill(modal, "bet_input", bet)
    await modal.on_submit(submit := FakeInteraction(user))  # a new interaction
    return submit


async def test_a_heist_settles_every_bet(cog, bot, monkeypatch):
    view, gate, task = await start(cog, monkeypatch)
    for user in CREW:
        i = await join(view, user, "5k")
        assert i.edits and not i.sent  # the lobby updated, no refusal
    lobby = layout_text(view)
    assert "Crew (3)" in lobby and "<@2> • $5,000" in lobby
    assert "Pot **$15,000**" in lobby
    gate.set()  # time's up
    await task
    assert view.is_finished()
    assert "underway" in layout_text(view)
    [join_button] = [c for c in view.walk_children() if getattr(c, "label", 0)]
    assert join_button.disabled  # no joining once it starts
    [results] = view.message.replies
    assert "Paid out" in layout_text(results["view"])
    for user in CREW:
        assert await bot.wallet(user.id) != 50_000  # won or lost
    await assert_books_balance(bot, *(u.id for u in CREW))


async def test_stopping_the_bot_mid_countdown_refunds_everyone(cog, bot, monkeypatch):
    view, _, task = await start(cog, monkeypatch)
    await join(view, CREW[0], "5k")
    await join(view, CREW[1], "10k")
    assert await bot.wallet(2) == 40_000
    cog.cog_unload()
    with pytest.raises(asyncio.CancelledError):
        await task
    for user in CREW:
        assert await bot.wallet(user.id) == 50_000
    await assert_books_balance(bot, *(u.id for u in CREW))


async def test_joining_twice_is_refused_privately(cog, monkeypatch):
    view, _, _ = await start(cog, monkeypatch)
    await join(view, CREW[1], "5k")
    i = await join(view, CREW[1], "5k")
    [refusal] = i.sent
    assert refusal["ephemeral"] and not i.modals


async def test_a_bet_you_cant_afford_is_refused_privately(cog, bot, monkeypatch):
    view, _, _ = await start(cog, monkeypatch)
    i = await join(view, CREW[1], "1m")
    [refusal] = i.sent
    assert refusal["ephemeral"]
    assert await bot.wallet(2) == 50_000


async def test_one_heist_at_a_time_per_boss(cog, monkeypatch):
    await start(cog, monkeypatch)
    await cog.heist.callback(cog, i := FakeInteraction(CREW[0]))
    [refusal] = i.sent
    assert refusal["ephemeral"]


async def test_no_heist_during_blackjack(cog, bot):
    bot.active_blackjack_players.add(1)
    await cog.heist.callback(cog, i := FakeInteraction(CREW[0]))
    [refusal] = i.sent
    assert refusal["ephemeral"] and not cog.tasks


async def test_the_bet_form_shows_the_crew_and_your_wallet(cog, monkeypatch):
    view, _, _ = await start(cog, monkeypatch)
    await join(view, CREW[0], "5k")
    await press(view, "Join heist", i := FakeInteraction(CREW[1]))
    [modal] = i.modals
    [crew] = [c for c in modal.children if isinstance(c, discord.ui.TextDisplay)]
    assert crew.content.startswith("👥 Crew **1** • 💰 Pot **$5,000** • 🎯 Escape")
    [about] = labels(modal).values()
    assert about.startswith("In your wallet: $50,000 • Bet ")
