"""DatabaseManager: queued transactions, nesting and rollback."""

import asyncio
from pathlib import Path

import pytest


async def balance(db, user_id=1):
    async with db.connection.execute(
        "SELECT balance FROM users WHERE user_id = ?", (user_id,)
    ) as cursor:
        return (await cursor.fetchone())[0]


async def add(db, amount, user_id=1):
    async with db.transaction():
        await db.connection.execute(
            "UPDATE users SET balance = balance + ? WHERE user_id = ?",
            (amount, user_id),
        )


async def test_concurrent_transactions_queue_instead_of_failing(db):
    await db._create_user_if_not_exists(1)

    async def bump():
        async with db.transaction():
            await db.connection.execute(
                "UPDATE users SET balance = balance + 1 WHERE user_id = 1"
            )
            await asyncio.sleep(0)  # let other tasks try to start theirs

    await asyncio.gather(*(bump() for _ in range(20)))
    assert await balance(db) == 20


async def test_nested_transaction_joins_the_outer_one(db):
    await db._create_user_if_not_exists(1)
    with pytest.raises(RuntimeError):
        async with db.transaction():
            await add(db, 50)  # opens its own transaction, which joins this one
            raise RuntimeError("abort")
    # The inner change rolled back with the outer transaction.
    assert await balance(db) == 0


async def test_committed_work_stays(db):
    await db._create_user_if_not_exists(1)
    await add(db, 7)
    assert await balance(db) == 7


async def test_new_users_get_every_stats_row(db):
    await db._create_user_if_not_exists(5)
    for table in ("user_game_stats", "user_bank_stats", "user_work_stats",
                  "user_steal_stats", "user_equipped_tools"):  # fmt: skip
        async with db.connection.execute(
            f"SELECT 1 FROM {table} WHERE user_id = 5"
        ) as cursor:
            assert await cursor.fetchone(), table


def test_no_code_uses_the_removed_legacy_modules():
    root = Path(__file__).resolve().parents[2]
    banned = ("from utils", "import utils", "from constants", "import constants",
              "from database import", "import database")  # fmt: skip
    offenders = [
        f"{path.relative_to(root)}: {line.strip()}"
        for path in [root / "main.py", *(root / "butterbot").rglob("*.py")]
        for line in path.read_text("utf-8").splitlines()
        if line.strip().startswith(banned)
    ]
    assert offenders == []
