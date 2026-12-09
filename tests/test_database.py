import asyncio

import pytest


async def test_concurrent_transactions_queue_instead_of_failing(db):
    await db._create_user_if_not_exists(1)

    async def bump():
        async with db.transaction():
            await db.connection.execute(
                "UPDATE users SET balance = balance + 1 WHERE user_id = 1"
            )
            await asyncio.sleep(0)  # let other tasks try to start theirs

    await asyncio.gather(*(bump() for _ in range(20)))
    assert await db.user_db.get_balance(1) == 20


async def test_nested_transaction_joins_the_outer_one(db):
    await db._create_user_if_not_exists(1)
    with pytest.raises(RuntimeError):
        async with db.transaction():
            await db.user_db.increment_balance(1, 50)  # opens its own transaction
            raise RuntimeError("abort")
    # The inner change rolled back with the outer transaction.
    assert await db.user_db.get_balance(1) == 0
