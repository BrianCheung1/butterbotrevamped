"""/steal end to end: a robbery moves exactly what it says between the two
players, and every refusal is private and moves nothing."""

import pytest

from butterbot.features.steal.cog import Steal
from tests.fakes import (
    FakeBot,
    FakeGuild,
    FakeInteraction,
    FakeUser,
    assert_books_balance,
    layout_text,
    press,
    refused,
)

THIEF, TARGET = FakeUser(1, "Thief"), FakeUser(2, "Target")


@pytest.fixture
async def bot(db):
    bot = FakeBot(db)
    await bot.economy.repo.set_wallet(1, 200_000)
    await bot.economy.repo.set_wallet(2, 500_000)
    return bot


@pytest.fixture
def cog(bot):
    return Steal(bot)


async def test_a_robbery_moves_money_between_the_two_only(cog, bot):
    await cog.steal.callback(cog, i := FakeInteraction(THIEF), TARGET)
    assert i.deferred and i.original_edits  # public result
    thief, target = await bot.wallet(1), await bot.wallet(2)
    assert thief != 200_000  # won or lost, money moved
    assert thief + target == 700_000
    await assert_books_balance(bot, 1, 2)


async def test_the_cooldown_refuses_a_second_try_privately(cog, bot):
    await cog.steal.callback(cog, FakeInteraction(THIEF), TARGET)
    before = (await bot.wallet(1), await bot.wallet(2))
    i = FakeInteraction(THIEF)
    await refused(cog, i, cog.steal.callback(cog, i, TARGET))
    assert not i.deferred
    assert (await bot.wallet(1), await bot.wallet(2)) == before


BOT = FakeUser(3, "Bot")
BOT.bot = True


@pytest.mark.parametrize(
    ("target", "in_blackjack"),
    [(THIEF, set()), (BOT, set()), (TARGET, {1}), (TARGET, {2})],
    ids=["self", "a bot", "thief in blackjack", "target in blackjack"],
)
async def test_refusals_are_private(cog, bot, target, in_blackjack):
    bot.active_blackjack_players |= in_blackjack
    await cog.steal.callback(cog, i := FakeInteraction(THIEF), target)
    [refusal] = i.sent
    assert refusal["ephemeral"] and not i.deferred
    assert await bot.wallet(1) == 200_000


async def test_no_target_opens_the_private_panel(cog):
    i = FakeInteraction(THIEF)
    i.guild = FakeGuild()
    await cog.steal.callback(cog, i, None)
    [panel] = i.sent
    assert panel["ephemeral"] and panel["view"] is not None


async def test_the_result_opens_the_protected_list_privately(cog, bot):
    await cog.steal.callback(cog, i := FakeInteraction(THIEF), TARGET)
    button = i.original_edits[-1]["view"]
    click = FakeInteraction(FakeUser(3, "Anyone"))
    click.guild = FakeGuild(TARGET)
    await press(button, "Protected players", click)
    [screen] = click.sent
    assert screen["ephemeral"] and "<@2> • safe <t:" in layout_text(screen["view"])
