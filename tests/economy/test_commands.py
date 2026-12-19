"""/give, /daily, /balance, /title and /bank run end to end against a test
database: who sees what, and that the money ledger matches every wallet."""

import pytest

from butterbot.core.layout import Still
from butterbot.features.economy.cog import Economy
from butterbot.features.economy.views import BankPanel
from tests.fakes import (
    FakeBot,
    FakeInteraction,
    FakeUser,
    assert_books_balance,
    layout_text,
    refused,
)

ME, THEM = FakeUser(1, "Me"), FakeUser(2, "Them")


@pytest.fixture
async def bot(db):
    bot = FakeBot(db)
    await bot.economy.repo.set_wallet(1, 10_000)
    await bot.economy.repo.set_wallet(2, 0)
    return bot


@pytest.fixture
def cog(bot):
    return Economy(bot)


# ---------------- /give ----------------


async def test_give_moves_money_and_shows_it_publicly(cog, bot):
    await cog.give.callback(cog, i := FakeInteraction(ME), THEM, "2.5k")
    assert i.deferred and i.original_edits  # public result
    assert (await bot.wallet(1), await bot.wallet(2)) == (7_500, 2_500)
    await assert_books_balance(bot, 1, 2)


async def test_give_all(cog, bot):
    await cog.give.callback(cog, FakeInteraction(ME), THEM, "all")
    assert (await bot.wallet(1), await bot.wallet(2)) == (0, 10_000)
    await assert_books_balance(bot, 1, 2)


@pytest.mark.parametrize(
    ("target", "amount", "says"),
    [
        (ME, "100", "yourself"),
        (FakeUser(3), "100", "bots"),
        (THEM, "20k", None),  # more than the wallet
        (THEM, "banana", None),
    ],
)
async def test_give_refusals_are_private_and_move_nothing(
    cog, bot, target, amount, says
):
    if target.id == 3:
        target.bot = True
    i = FakeInteraction(ME)
    reply = await refused(cog, i, cog.give.callback(cog, i, target, amount))
    if says:
        assert says in reply["embed"].description
    assert not i.deferred
    assert (await bot.wallet(1), await bot.wallet(2)) == (10_000, 0)


async def test_no_giving_during_blackjack(cog, bot):
    bot.active_blackjack_players.add(1)
    i = FakeInteraction(ME)
    await refused(cog, i, cog.give.callback(cog, i, THEM, "100"))
    assert await bot.wallet(2) == 0


# ---------------- /daily ----------------


async def test_daily_pays_once_a_day(cog, bot):
    await cog.daily.callback(cog, first := FakeInteraction(ME))
    [claim] = first.sent
    assert not claim.get("ephemeral")  # a claim is public
    paid = await bot.wallet(1) - 10_000
    assert paid > 0

    await cog.daily.callback(cog, second := FakeInteraction(ME))
    [again] = second.sent
    assert again["ephemeral"]  # already claimed: private
    assert await bot.wallet(1) - 10_000 == paid
    await assert_books_balance(bot, 1)


# ---------------- Looking ----------------


async def test_balance_of_someone_else(cog):
    await cog.balance.callback(cog, i := FakeInteraction(ME), THEM)
    [reply] = i.sent
    assert "Them" in str(reply["embed"].to_dict())


async def test_no_titles_yet_is_private(cog):
    await cog.title.callback(cog, i := FakeInteraction(ME))
    [reply] = i.sent
    assert reply["ephemeral"] and "view" not in reply


async def test_someone_elses_bank_is_read_only(cog):
    await cog.bank.callback(cog, i := FakeInteraction(ME), THEM)
    [reply] = i.sent
    assert isinstance(reply["view"], Still) and "Bank • Them" in layout_text(
        reply["view"]
    )


async def test_your_own_bank_opens_the_panel(cog):
    await cog.bank.callback(cog, i := FakeInteraction(ME))
    [reply] = i.sent
    assert isinstance(reply["view"], BankPanel)


# ---------------- Nightly interest ----------------


@pytest.fixture
def posts(bot, monkeypatch) -> list:
    """What the nightly interest posted."""
    sent = []

    async def broadcast(bot, key, embed, view=None, event=None):
        sent.append(embed)

    monkeypatch.setattr(bot.channels, "broadcast", broadcast)
    return sent


async def test_nightly_interest_pays_banks_and_records_it(cog, bot, posts):
    await bot.economy.deposit(1, "10000")
    await cog.daily_interest.coro(cog)
    assert (await bot.economy.bank(1)).balance == 10_050
    [post] = posts
    text = layout_text(post)
    assert "**$50** paid to 1 bank account" in text and "<@1>" in text
    await assert_books_balance(bot, 1)


async def test_interest_is_paid_once_a_day(cog, bot, posts):
    """The start-up catch-up after a midnight run (or a second run) pays nothing."""
    await bot.economy.deposit(1, "10000")
    await cog.daily_interest.coro(cog)
    await cog.close_the_day()  # e.g. a restart later the same day
    assert (await bot.economy.bank(1)).balance == 10_050
    assert len(posts) == 1
    await assert_books_balance(bot, 1)


async def test_no_post_on_a_night_no_bank_earned(cog, posts):
    await cog.daily_interest.coro(cog)
    assert posts == []
