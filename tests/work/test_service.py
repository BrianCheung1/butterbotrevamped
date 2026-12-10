"""Work, shop and equip against a real SQLite database."""

import asyncio
import random
from datetime import UTC, datetime, timedelta

import pytest

from butterbot.features.economy import buffs
from butterbot.features.economy.errors import InsufficientFunds
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.work import rules
from butterbot.features.work.errors import (
    AlreadyOwned,
    LevelTooLow,
    NotOwned,
    StrongerBuffActive,
)
from butterbot.features.work.repository import WorkRepository
from butterbot.features.work.rules import WorkType
from butterbot.features.work.service import WorkService


@pytest.fixture
async def economy(db):
    return EconomyRepository(db)


@pytest.fixture
async def repo(db, economy):
    return WorkRepository(db, economy)


@pytest.fixture
async def service(repo):
    return WorkService(repo, random.Random(5))


async def set_level(db, user_id, stat, level):
    await db._create_user_if_not_exists(user_id)
    await db.connection.execute(
        f"UPDATE user_work_stats SET {stat} = ? WHERE user_id = ?", (level, user_id)
    )
    await db.connection.commit()


async def bank(db, user_id):
    async with db.connection.execute(
        "SELECT bank_level, bank_cap FROM user_bank_stats WHERE user_id = ?",
        (user_id,),
    ) as cursor:
        return tuple(await cursor.fetchone())


# ---------------- Work ----------------


async def test_work_pays_and_records_xp_together(service, repo, economy):
    await economy.set_wallet(1, 1_000)
    result = await service.work(1, WorkType.MINING)
    stats = await repo.work_stats(1)
    assert stats["total_mining"] == 1
    assert stats["total_mining_value"] == result.catch.value
    assert stats["mining_xp"] == result.total_xp
    # The balance shown is the one in the database.
    assert result.record.balance == await economy.wallet(1)
    assert result.prev_balance == 1_000


async def test_failed_pay_rolls_back_the_xp(service, repo, economy, monkeypatch):
    await economy.set_wallet(1, 0)

    async def broken(*args):
        raise RuntimeError("disk full")

    monkeypatch.setattr(economy, "credit_wallet", broken)
    with pytest.raises(RuntimeError):
        await service.work(1, WorkType.FISHING)
    stats = await repo.work_stats(1)
    assert stats["total_fishing"] == 0
    assert stats["fishing_xp"] == 0


async def test_level_up_uses_the_new_level_for_pay(repo, economy, db):
    rec = await repo.record_work(1, WorkType.MINING, 100, 60, 0.0)
    assert rec.leveled_up and rec.level == 2
    assert rec.next_level_xp == rules.xp_for_level(3)
    assert rec.pay.total == 104  # 2% a level


async def test_a_big_xp_gain_can_cross_several_levels(repo, db):
    rec = await repo.record_work(1, WorkType.MINING, 100, rules.xp_for_level(5), 0.0)
    assert rec.level == 5


async def test_recalculating_levels_only_raises_them(repo, db):
    await set_level(db, 1, "mining_xp", rules.xp_for_level(12) + 1)
    await set_level(db, 1, "fishing_level", 10)  # set by hand, almost no XP
    assert await repo.recalculate_levels() == 1
    stats = await repo.work_stats(1)
    assert (stats["mining_level"], stats["fishing_level"]) == (12, 10)
    assert stats["fishing_next_level_xp"] == rules.xp_for_level(11)
    assert await repo.recalculate_levels() == 0  # nothing left to change


async def test_tool_bonus_applies_when_equipped(service, db, economy):
    await set_level(db, 1, "mining_level", 10)
    await economy.set_wallet(1, 75_000)
    await service.buy(1, "pickaxe_wooden")
    await service.equip(1, "PICKAXE_Wooden")
    result = await service.work(1, WorkType.MINING)
    assert result.tool == "pickaxe_wooden"
    assert result.record.pay.tool_bonus == int(result.catch.value * 0.25)


async def test_equipping_needs_the_level_too(service, db):
    # Owned from before levels were checked on equip.
    await db._create_user_if_not_exists(1)
    await db.connection.execute(
        "INSERT INTO user_inventory (user_id, item_name) VALUES (1, 'pickaxe_iron')"
    )
    with pytest.raises(LevelTooLow):
        await service.equip(1, "pickaxe_iron")


# ---------------- Shop ----------------


async def test_not_enough_money_buys_nothing(service, economy, db):
    await economy.set_wallet(1, 100)
    with pytest.raises(InsufficientFunds):
        await service.buy(1, "bank_upgrade")
    assert await economy.wallet(1) == 100
    assert await bank(db, 1) == (1, 1_000_000)


async def test_concurrent_bank_upgrades_each_pay_their_own_price(service, economy, db):
    await economy.set_wallet(1, 1_500_000)
    bought = await asyncio.gather(
        service.buy(1, "bank_upgrade"), service.buy(1, "bank_upgrade")
    )
    assert sorted(b.price for b in bought) == [500_000, 1_000_000]
    assert await economy.wallet(1) == 0
    assert await bank(db, 1) == (3, 2_000_000)


async def test_tool_needs_the_level(service, economy):
    await economy.set_wallet(1, 100_000)
    with pytest.raises(LevelTooLow):
        await service.buy(1, "pickaxe_wooden")
    assert await economy.wallet(1) == 100_000


async def test_tool_you_own_cant_be_bought_again(service, economy, db):
    await set_level(db, 1, "mining_level", 10)
    await economy.set_wallet(1, 100_000)
    await service.buy(1, "pickaxe_wooden")
    with pytest.raises(AlreadyOwned):
        await service.buy(1, "pickaxe_wooden")
    # Still refused once it's equipped and out of the inventory.
    await service.equip(1, "pickaxe_wooden")
    with pytest.raises(AlreadyOwned):
        await service.buy(1, "pickaxe_wooden")
    assert await economy.wallet(1) == 25_000


async def test_failure_applying_an_item_refunds_the_money(
    repo, economy, db, monkeypatch
):
    await set_level(db, 1, "mining_level", 10)
    await economy.set_wallet(1, 100_000)
    real_execute = db.connection.execute

    def failing(sql, *args):
        if sql.startswith("INSERT INTO user_inventory"):
            raise RuntimeError("disk full")
        return real_execute(sql, *args)

    monkeypatch.setattr(db.connection, "execute", failing)
    with pytest.raises(RuntimeError):
        await repo.buy_tool(1, "pickaxe_wooden")
    monkeypatch.undo()
    assert await economy.wallet(1) == 100_000


# ---------------- Buffs ----------------


async def test_weaker_buff_cant_replace_a_stronger_one(service, repo, economy):
    await economy.set_wallet(1, 2_000_000)
    await service.buy(1, "exp_exp_boost_100")
    with pytest.raises(StrongerBuffActive):
        await service.buy(1, "exp_exp_boost_50")
    with pytest.raises(StrongerBuffActive):
        await service.buy(1, "exp_exp_boost_100")
    assert (await repo.active_buffs(1))["exp"].multiplier == 2.0
    assert await economy.wallet(1) == 1_940_000


async def test_stronger_buff_replaces_a_weaker_one(service, repo, economy):
    await economy.set_wallet(1, 2_000_000)
    await service.buy(1, "exp_exp_boost_50")
    await service.buy(1, "exp_exp_boost_100")
    assert (await repo.active_buffs(1))["exp"].multiplier == 2.0


async def test_lower_steal_resistance_counts_as_stronger(repo, economy):
    await economy.set_wallet(1, 1_000_000)
    await repo.buy_buff(1, "steal_anti_theft_aura")
    with pytest.raises(StrongerBuffActive):
        await repo.buy_buff(1, "steal_anti_theft_aura")


async def test_buff_runs_out_after_its_duration(repo, economy):
    await economy.set_wallet(1, 1_000_000)
    start = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    await repo.buy_buff(1, "exp_exp_boost_50", now=start)  # 1 hour
    assert "exp" in await repo.active_buffs(1, start + timedelta(minutes=59))
    assert "exp" not in await repo.active_buffs(1, start + timedelta(minutes=61))


async def test_old_iso_buff_rows_still_expire_on_time(repo, db):
    await db._create_user_if_not_exists(1)
    expires = datetime(2026, 1, 1, 12, 30, tzinfo=UTC)
    await db.connection.execute(
        "INSERT INTO user_buffs (user_id, buff_type, multiplier, expires_at) "
        "VALUES (1, 'exp', 1.5, ?)",
        (expires.isoformat(),),
    )
    await db.connection.commit()
    buffs = await repo.active_buffs(1, datetime(2026, 1, 1, 12, 29, tzinfo=UTC))
    assert buffs["exp"].expires_at == expires
    assert not await repo.active_buffs(1, datetime(2026, 1, 1, 12, 31, tzinfo=UTC))


async def test_buff_reader_skips_expired_old_rows(db):
    await db._create_user_if_not_exists(1)
    past = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    await db.connection.execute(
        "INSERT INTO user_buffs (user_id, buff_type, multiplier, expires_at) "
        "VALUES (1, 'steal_success', 1.1, ?)",
        (past,),
    )
    await db.connection.commit()
    assert await buffs.active_buffs(db.connection, 1) == {}


# ---------------- Equip ----------------


async def test_equip_stores_the_real_name_whatever_the_case(service, repo, economy, db):
    await set_level(db, 1, "fishing_level", 10)
    await economy.set_wallet(1, 75_000)
    await service.buy(1, "fishingrod_wooden")
    assert await service.equip(1, " FishingRod_WOODEN ") == "fishingrod_wooden"
    assert (await repo.equipped(1))["fishingrod"] == "fishingrod_wooden"


async def test_equip_a_tool_you_dont_have(service):
    with pytest.raises(NotOwned):
        await service.equip(1, "pickaxe_wooden")


async def inventory(db, user_id):
    async with db.connection.execute(
        "SELECT item_name, quantity FROM user_inventory WHERE user_id = ?", (user_id,)
    ) as cursor:
        return {name: qty for name, qty in await cursor.fetchall()}


async def test_equipping_swaps_the_old_tool_back_into_the_inventory(repo, db):
    await db._create_user_if_not_exists(1)
    await db.connection.executemany(
        "INSERT INTO user_inventory (user_id, item_name, quantity) VALUES (1, ?, 1)",
        [("pickaxe_wooden",), ("pickaxe_stone",)],
    )
    await db.connection.commit()
    assert await repo.equip(1, "pickaxe_wooden") is None
    assert await inventory(db, 1) == {"pickaxe_stone": 1}
    assert await repo.equip(1, "pickaxe_stone") == "pickaxe_wooden"
    assert await inventory(db, 1) == {"pickaxe_wooden": 1}
    assert (await repo.equipped(1))["pickaxe"] == "pickaxe_stone"
    # Equipping what you already hold changes nothing.
    assert await repo.equip(1, "pickaxe_stone") == "pickaxe_stone"
    assert await inventory(db, 1) == {"pickaxe_wooden": 1}
