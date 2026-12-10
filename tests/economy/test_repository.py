"""Money moves against a real SQLite database, including concurrent commands."""

import asyncio
from datetime import UTC, datetime

import pytest

from butterbot.features.economy import errors
from butterbot.features.economy.repository import EconomyRepository

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
async def repo(db):
    return EconomyRepository(db)


async def set_bank(db, user_id, balance, cap=1_000_000):
    await db._create_user_if_not_exists(user_id)
    await db.connection.execute(
        "UPDATE user_bank_stats SET bank_balance = ?, bank_cap = ? WHERE user_id = ?",
        (balance, cap, user_id),
    )
    await db.connection.commit()


async def test_transfer_moves_money(repo):
    await repo.set_wallet(1, 500)
    assert await repo.transfer(1, 2, 200) == (300, 200)


async def test_transfer_without_funds_changes_nothing(repo):
    await repo.set_wallet(1, 100)
    with pytest.raises(errors.InsufficientFunds):
        await repo.transfer(1, 2, 101)
    assert await repo.wallet(1) == 100
    assert await repo.wallet(2) == 0


async def test_concurrent_transfers_cannot_overdraw(repo):
    await repo.set_wallet(1, 100)
    results = await asyncio.gather(
        *(repo.transfer(1, 2, 60) for _ in range(5)), return_exceptions=True
    )
    assert sum(not isinstance(x, Exception) for x in results) == 1
    assert await repo.wallet(1) == 40
    assert await repo.wallet(2) == 60


async def test_concurrent_full_withdrawals_pay_once(repo, db):
    await set_bank(db, 1, 1_000)
    results = await asyncio.gather(
        repo.withdraw(1, 1_000), repo.withdraw(1, 1_000), return_exceptions=True
    )
    assert sum(isinstance(x, errors.InsufficientFunds) for x in results) == 1
    assert await repo.wallet(1) == 1_000
    assert (await repo.bank(1)).balance == 0


async def test_deposit_stops_at_the_cap(repo, db):
    await set_bank(db, 1, 900, cap=1_000)
    await repo.set_wallet(1, 500)
    moved = await repo.deposit(1, 500)
    # Takes only what fills the bank after its 1% fee.
    assert (moved.amount, moved.fee, moved.wallet, moved.bank) == (100, 1, 399, 1_000)
    with pytest.raises(errors.BankFull):
        await repo.deposit(1, 1)


async def test_deposit_needs_the_money(repo):
    await repo.set_wallet(1, 50)
    with pytest.raises(errors.InsufficientFunds):
        await repo.deposit(1, 51)
    assert await repo.wallet(1) == 50
    assert (await repo.bank(1)).balance == 0


async def test_concurrent_daily_claims_pay_once(repo):
    state = await repo.daily_state(1)
    results = await asyncio.gather(
        *(repo.claim_daily(1, 1_000, 1, state.last_claim, NOW) for _ in range(3)),
        return_exceptions=True,
    )
    assert sum(isinstance(x, errors.AlreadyClaimed) for x in results) == 2
    assert await repo.wallet(1) == 1_000
    after = await repo.daily_state(1)
    assert (after.streak, after.last_claim) == (1, "2026-01-01 12:00:00")


async def test_interest_stops_at_the_bank_cap(repo, db):
    await set_bank(db, 1, 999_500, cap=1_000_000)  # would get 999
    await set_bank(db, 2, 1_000_000, cap=1_000_000)  # already full
    assert await repo.apply_interest() == 1
    assert (await repo.bank(1)).balance == 1_000_000
    assert (await repo.bank(2)).balance == 1_000_000


async def test_interest_in_one_pass(repo, db):
    await set_bank(db, 1, 10_000)
    await set_bank(db, 2, 199)  # 0.5% rounds down to 0: no interest
    await set_bank(db, 3, 0)
    assert await repo.apply_interest() == 1
    assert (await repo.bank(1)).balance == 10_050
    assert (await repo.bank(2)).balance == 199
