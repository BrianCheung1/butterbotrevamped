"""The bank's numbers: doubling space, upgrade payback, interest and the deposit fee."""

import pytest

from butterbot.features.economy import rules
from butterbot.features.economy.repository import EconomyRepository


def test_space_doubles_each_level():
    assert [rules.bank_cap(level) for level in range(1, 7)] == [
        1_000_000, 2_000_000, 4_000_000, 8_000_000, 16_000_000, 32_000_000,
    ]  # fmt: skip
    assert rules.bank_cap(0) == rules.bank_cap(1)
    assert rules.bank_cap(99) == rules.bank_cap(rules.MAX_BANK_LEVEL)


def test_each_upgrade_pays_for_itself_in_50_days_of_interest():
    assert rules.upgrade_payback_days() == 50
    for level in range(1, rules.MAX_BANK_LEVEL):
        added = rules.bank_cap(level + 1) - rules.bank_cap(level)
        price = rules.bank_upgrade_price(level)
        assert price == added // 4
        days = price / (
            rules.interest(rules.bank_cap(level + 1))
            - rules.interest(rules.bank_cap(level))
        )
        assert days == pytest.approx(50)


def test_a_full_starter_bank_earns_about_a_daily():
    assert rules.interest(rules.BANK_START_CAP) == 5_000


@pytest.mark.parametrize("room", [0, 1, 99, 100, 990, 123_457, 1_000_000])
@pytest.mark.parametrize("asked", [1, 99, 100, 1_000, 1_000_000, 5_000_000])
def test_deposit_takes_the_fee_and_never_overfills(asked, room):
    taken, fee, landed = rules.split_deposit(asked, room)
    assert taken <= asked and landed <= room
    assert fee == taken // 100 and landed == taken - fee
    if taken < asked:  # stopped by the space: one more coin wouldn't fit
        assert (taken + 1) - rules.deposit_fee(taken + 1) > room


def test_small_deposits_are_free():
    assert rules.split_deposit(99, 1_000) == (99, 0, 99)
    assert rules.split_deposit(100, 1_000) == (100, 1, 99)


async def test_existing_banks_grow_to_their_level_and_never_shrink(db):
    repo = EconomyRepository(db)
    for user_id, level, cap in [
        (1, 1, 1_000_000),
        (2, 2, 1_500_000),
        (3, 3, 9_000_000),
    ]:
        await db._create_user_if_not_exists(user_id)
        await db.connection.execute(
            "UPDATE user_bank_stats SET bank_level = ?, bank_cap = ? WHERE user_id = ?",
            (level, cap, user_id),
        )
        await db.connection.commit()
    assert await repo.resize_banks() == 1  # only level 2 was short
    assert [(await repo.bank(u)).cap for u in (1, 2, 3)] == [
        1_000_000, 2_000_000, 9_000_000,
    ]  # fmt: skip
    assert await repo.resize_banks() == 0  # safe on every start
