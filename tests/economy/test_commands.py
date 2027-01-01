"""/give, /daily, /balance and /bank run end to end against a test
database: who sees what, and that the money ledger matches every wallet."""

import discord
import pytest

from butterbot.core.layout import Still
from butterbot.features.economy.cog import Economy
from butterbot.features.economy.views import BankPanel
from tests.fakes import (
    FakeBot,
    FakeInteraction,
    FakeMessage,
    FakeUser,
    assert_books_balance,
    items,
    layout_text,
    press,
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


async def test_give_all_asks_first(cog, bot):
    await cog.give.callback(cog, i := FakeInteraction(ME), THEM, "all")
    [ask] = i.sent
    assert "all of your wallet" in ask["embed"].description
    assert (await bot.wallet(1), await bot.wallet(2)) == (10_000, 0)  # not yet
    await press(ask["view"], "Give", click := FakeInteraction(ME))
    await press(ask["view"], "Give", FakeInteraction(ME))  # a second click: nothing
    assert "Money sent" in click.edits[0]["embed"].title
    assert (await bot.wallet(1), await bot.wallet(2)) == (0, 10_000)
    await assert_books_balance(bot, 1, 2)


async def test_give_more_than_half_can_be_cancelled(cog, bot):
    await cog.give.callback(cog, i := FakeInteraction(ME), THEM, "6k")
    [ask] = i.sent
    assert "60% of your wallet" in ask["embed"].description
    assert not await ask["view"].interaction_check(FakeInteraction(THEM))
    await press(ask["view"], "Cancel", click := FakeInteraction(ME))
    assert click.edits[0]["view"] is None
    assert (await bot.wallet(1), await bot.wallet(2)) == (10_000, 0)


async def test_give_confirm_rechecks_the_wallet(cog, bot):
    await cog.give.callback(cog, i := FakeInteraction(ME), THEM, "all")
    await bot.economy.repo.set_wallet(1, 5)  # spent meanwhile
    await press(i.sent[0]["view"], "Give", click := FakeInteraction(ME))
    assert "Not sent" in click.edits[0]["embed"].title
    assert await bot.wallet(2) == 0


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


async def test_daily_shows_the_lottery_in_its_own_section(cog):
    await cog.daily.callback(cog, first := FakeInteraction(ME))
    card = first.sent[0]["view"]
    parts = [layout_text(part) for part in _parts(card)]
    [section] = [p for p in parts if "Lottery" in p]
    assert "**+1 free ticket** • you now have **1 free ticket** saved" in section
    assert "Tonight's lottery jackpot is **$" in section
    assert "Streak" not in section  # the streak is its own part


def _parts(card) -> list[list]:
    """A card's items split at its dividers."""
    parts = [[]]
    for item in card.children[0].children:
        if isinstance(item, discord.ui.Separator):
            parts.append([])
        else:
            parts[-1].append(item)
    return parts


async def test_daily_points_to_mine_and_fish(cog):
    await cog.daily.callback(cog, first := FakeInteraction(ME))
    assert "-# 💡 Earn more with /mine or /fish" in layout_text(first.sent[0]["view"])
    await cog.daily.callback(cog, second := FakeInteraction(ME))
    assert "/mine or /fish until then" in layout_text(second.sent[0]["view"])


async def test_a_streak_reminder_dm_has_a_claim_daily_button(cog, bot, monkeypatch):
    """The DM's button claims /daily (one tap keeps the streak), then goes."""
    dms = []

    class Member:
        name = "Me"

        async def send(self, **kwargs):
            dms.append(kwargs)

    async def due():
        return [(1, 6)]

    async def reminded(user_id):
        pass

    monkeypatch.setattr(bot.economy, "due_reminders", due)
    monkeypatch.setattr(bot.economy, "mark_reminded", reminded)
    monkeypatch.setattr(bot, "get_user", lambda user_id: Member(), raising=False)
    await cog.streak_reminders.coro(cog)
    [dm] = dms
    reminder = dm["view"]
    assert "6-day" in layout_text(reminder) and "embed" not in dm
    [claim] = [c for c in items(reminder) if getattr(c, "label", "") == "Claim daily"]
    assert claim.custom_id == "daily:claim"  # fixed: works after a restart

    i = FakeInteraction(ME)
    i.message = FakeMessage()
    await press(reminder, "Claim daily", i)
    assert await bot.wallet(1) > 10_000 and not i.sent[0].get("ephemeral")
    closed = i.message.edits[0]["view"]
    assert "Daily claimed" in layout_text(closed) and not any(
        getattr(c, "label", "") == "Claim daily" for c in items(closed)
    )

    again = FakeInteraction(ME)
    again.message = FakeMessage()
    await press(reminder, "Claim daily", again)  # an older reminder's button
    assert again.sent[0]["ephemeral"] and again.message.edits == []
    await assert_books_balance(bot, 1)


# ---------------- Looking ----------------


async def test_balance_of_someone_else_is_a_card_to_look_at(cog):
    await cog.balance.callback(cog, i := FakeInteraction(ME), THEM)
    [reply] = i.sent
    assert isinstance(reply["view"], Still)
    text = layout_text(reply["view"])
    assert "## 💰 Balance • Them" in text and "**🔥 Daily streak** 0 days" in text


async def test_your_balance_has_the_bank_buttons(cog, bot):
    await bot.economy.repo.deposit(1, 4_000)
    await cog.balance.callback(cog, i := FakeInteraction(ME), None)
    [reply] = i.sent
    panel = reply["view"]
    assert isinstance(panel, BankPanel)
    assert "**💎 Net worth** **$10,000**" in layout_text(panel)
    await press(panel, "Withdraw all", FakeInteraction(ME))
    text = layout_text(panel)
    assert "## 💰 Balance" in text and "**💎 Net worth** **$10,000**" in text
    assert await bot.wallet(1) == 10_000


async def test_an_empty_wallet_points_to_daily_mine_and_fish(cog, bot):
    await bot.economy.repo.set_wallet(1, 0)
    await cog.balance.callback(cog, i := FakeInteraction(ME), None)
    text = layout_text(i.sent[0]["view"])
    assert "💡 /daily is ready • Earn more with /mine or /fish" in text
    await cog.balance.callback(cog, other := FakeInteraction(THEM), ME)
    assert "💡" not in layout_text(other.sent[0]["view"])  # only on your own


async def test_the_tip_notices_a_claim_made_while_the_panel_is_open(cog, bot):
    await bot.economy.repo.set_wallet(1, 100)
    await cog.balance.callback(cog, i := FakeInteraction(ME), None)
    panel = i.sent[0]["view"]
    assert "/daily is ready" in layout_text(panel)
    await cog.daily.callback(cog, FakeInteraction(ME))
    await bot.economy.repo.set_wallet(1, 100)
    await press(panel, "Deposit all", FakeInteraction(ME))
    text = layout_text(panel)
    assert "💡 Earn more with /mine or /fish" in text and "/daily is ready" not in text


async def test_a_full_wallet_still_gets_the_tip(cog):
    await cog.balance.callback(cog, i := FakeInteraction(ME), None)
    assert "💡 /daily is ready" in layout_text(i.sent[0]["view"])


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


async def test_right_click_give_money_asks_for_an_amount(cog, bot):
    from tests.fakes import fill, labels

    await cog.give_menu(opened := FakeInteraction(ME), THEM)
    form = opened.modals[0]
    assert labels(form) == {"Amount": "In your wallet: $10,000"}
    fill(form, "amount", "2k")
    await form.on_submit(FakeInteraction(ME))
    assert (await bot.wallet(1), await bot.wallet(2)) == (8_000, 2_000)
    fill(form, "amount", "banana")
    await form.on_submit(bad := FakeInteraction(ME))
    assert bad.sent[0]["ephemeral"]  # refused privately, nothing moved
    assert await bot.wallet(2) == 2_000
    await assert_books_balance(bot, 1, 2)
