"""Many players (or one impatient player) at once: the same actions started
together with asyncio.gather, as Discord delivers them. Money must add up,
nothing goes negative and nothing pays twice."""

import asyncio

import pytest

from butterbot.features.economy.errors import EconomyError
from butterbot.features.gambling.cog import Gambling
from butterbot.features.lottery import rules as lottery_rules
from butterbot.features.steal.config import MIN_BALANCE_TO_STEAL
from butterbot.features.work.cog import Work
from tests.fakes import FakeBot, FakeInteraction, FakeResponse, assert_books_balance

N = 20  # how many at once


@pytest.fixture
async def bot(db):
    return FakeBot(db)


async def at_once(*calls):
    """Run the calls together; returns (results, errors)."""
    out = await asyncio.gather(*calls, return_exceptions=True)
    errors = [r for r in out if isinstance(r, BaseException)]
    unexpected = [e for e in errors if not isinstance(e, EconomyError)]
    assert not unexpected, f"crashed: {unexpected!r}"
    return [r for r in out if not isinstance(r, BaseException)], errors


@pytest.fixture
def yielding_defer(monkeypatch):
    """Discord's defer is a web request: other clicks run while it waits."""
    original = FakeResponse.defer

    async def defer(self, **kwargs):
        await original(self, **kwargs)
        await asyncio.sleep(0.01)

    monkeypatch.setattr(FakeResponse, "defer", defer)


# ---------------- Economy ----------------


async def test_gives_from_one_wallet_never_overdraw(bot):
    repo = bot.economy.repo
    await repo.set_wallet(1, 1_000)
    done, refused = await at_once(
        *(bot.economy.give(1, 2 + n % 2, 100) for n in range(N))
    )
    assert len(done) == 10 and len(refused) == N - 10
    assert await repo.wallet(1) == 0
    assert await repo.wallet(2) + await repo.wallet(3) == 1_000
    await assert_books_balance(bot, 1, 2, 3)


async def test_gives_both_ways_keep_the_total(bot):
    repo = bot.economy.repo
    await repo.set_wallet(1, 500)
    await repo.set_wallet(2, 500)
    await at_once(*(bot.economy.give(1 + n % 2, 2 - n % 2, 100) for n in range(N)))
    one, two = await repo.wallet(1), await repo.wallet(2)
    assert one >= 0 and two >= 0 and one + two == 1_000
    await assert_books_balance(bot, 1, 2)


async def test_deposits_and_withdrawals_keep_the_total(bot):
    repo = bot.economy.repo
    await repo.set_wallet(1, 5_000)
    calls = [
        bot.economy.deposit(1, "1000") if n % 2 else bot.economy.withdraw(1, "1000")
        for n in range(N)
    ]
    await at_once(*calls)
    wallet, bank = await repo.wallet(1), (await repo.bank(1)).balance
    assert wallet >= 0 and bank >= 0 and wallet + bank == 5_000
    await assert_books_balance(bot, 1)


async def test_daily_pays_once(bot):
    done, refused = await at_once(*(bot.economy.claim_daily(1) for _ in range(N)))
    assert len(done) == 1 and len(refused) == N - 1
    await assert_books_balance(bot, 1)


async def test_a_new_player_is_created_once(bot, monkeypatch):
    from butterbot.core import database

    errors = []
    monkeypatch.setattr(database.logger, "error", errors.append)
    await at_once(*(bot.economy.repo.wallet(77) for _ in range(N)))
    assert not errors, "a lost race was logged as an error"
    async with bot.database.connection.execute(
        "SELECT COUNT(*) FROM users WHERE user_id = 77"
    ) as cursor:
        assert (await cursor.fetchone())[0] == 1


# ---------------- Gambling ----------------


@pytest.mark.parametrize("game", ["play_roll", "play_slots"])
async def test_games_at_once_never_bet_money_twice(bot, game):
    await bot.economy.repo.set_wallet(1, 10_000)
    play = getattr(bot.gambling, game)
    done, refused = await at_once(*(play(1, 1_000) for _ in range(N)))
    assert len(done) + len(refused) == N
    assert await bot.wallet(1) >= 0
    await assert_books_balance(bot, 1)


async def test_play_again_double_click_plays_once(bot, yielding_defer):
    await bot.economy.repo.set_wallet(1, 100_000)
    cog = Gambling(bot)
    await cog.roll.callback(cog, first := FakeInteraction(), "1000")
    again = first.original_edits[0]["view"]
    button = next(c for c in again.children if getattr(c, "label", "") == "Roll again")
    await at_once(
        button.callback(FakeInteraction()), button.callback(FakeInteraction())
    )
    async with bot.database.connection.execute(
        "SELECT COUNT(*) FROM money_ledger WHERE user_id = 1 AND reason = 'bet'"
    ) as cursor:
        bets = (await cursor.fetchone())[0]
    assert bets == 2, "a double click on Roll again played two games"
    await assert_books_balance(bot, 1)


# ---------------- Lottery ----------------


async def test_lottery_never_sells_past_the_limit(bot):
    await bot.economy.repo.set_wallet(1, 10_000_000)
    done, _ = await at_once(*(bot.lottery.buy(1, 10) for _ in range(N)))
    assert max(total for total, _ in done) == lottery_rules.MAX_TICKETS
    paid = 10_000_000 - await bot.wallet(1)
    assert paid == lottery_rules.MAX_TICKETS * lottery_rules.TICKET_PRICE
    await assert_books_balance(bot, 1)


# ---------------- Steal ----------------


async def test_two_thieves_cant_both_rob_one_target(bot):
    repo = bot.economy.repo
    for user_id in (1, 2, 3):
        await repo.set_wallet(user_id, MIN_BALANCE_TO_STEAL * 5)
    done, refused = await at_once(bot.steal.steal(1, 3), bot.steal.steal(2, 3))
    assert len(done) == 1 and len(refused) == 1
    await assert_books_balance(bot, 1, 2, 3)


async def test_one_thief_cant_rob_two_targets_at_once(bot):
    repo = bot.economy.repo
    for user_id in (1, 2, 3):
        await repo.set_wallet(user_id, MIN_BALANCE_TO_STEAL * 5)
    done, refused = await at_once(bot.steal.steal(1, 2), bot.steal.steal(1, 3))
    assert len(done) == 1 and len(refused) == 1
    await assert_books_balance(bot, 1, 2, 3)


# ---------------- Heist ----------------


async def test_heist_joins_at_once_take_one_bet_each(bot):
    for user_id in range(1, 6):
        await bot.economy.repo.set_wallet(user_id, 10_000)
    heist = bot.heist.start(99)
    other = bot.heist.start(98)
    calls = [bot.heist.join(heist, 1, "1000") for _ in range(5)]
    calls += [bot.heist.join(other, 1, "1000")]  # the same player, another heist
    calls += [bot.heist.join(heist, u, "1000") for u in range(2, 6)]
    await at_once(*calls)
    assert heist.pot + other.pot == 5_000  # player 1 once, plus four others
    await bot.heist.finish(heist)
    await bot.heist.finish(other)
    await assert_books_balance(bot, *range(1, 6))


# ---------------- Work ----------------


async def test_mine_twice_at_once_opens_one_session(bot, yielding_defer):
    await bot.economy.repo.set_wallet(1, 0)
    cog = Work(bot)
    first, second = FakeInteraction(), FakeInteraction()
    await at_once(cog.mine.callback(cog, first), cog.mine.callback(cog, second))
    sessions = [i for i in (first, second) if any("view" in f for f in i.followups)]
    assert len(sessions) == 1, "two /mine at once opened two work sessions"
    await assert_books_balance(bot, 1)
