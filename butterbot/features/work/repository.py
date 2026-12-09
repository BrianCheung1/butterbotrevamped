"""Database access for work pay, XP, shop purchases, buffs and tools.

Each purchase takes the money and applies the item in one transaction, so a
failure part way refunds the money, and the price is read inside it, so two
quick buys can't both pay the old price.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from butterbot.core.clock import to_db_time, utcnow
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.work import rules
from butterbot.features.work.errors import (
    AlreadyOwned,
    NotOwned,
    StrongerBuffActive,
    UnknownItem,
)
from butterbot.features.work.rules import WorkType
from database import DatabaseManager


@dataclass(frozen=True)
class Buff:
    multiplier: float
    expires_at: datetime


@dataclass(frozen=True)
class WorkRecord:
    level: int
    xp: int
    next_level_xp: int
    leveled_up: bool
    pay: rules.Pay
    balance: int  # wallet after being paid, read back from the database


def _parse_time(text: str) -> datetime:
    """Read a stored time: the DB format, or the ISO text older rows used."""
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class WorkRepository:
    def __init__(self, db: DatabaseManager, economy: EconomyRepository) -> None:
        self.db = db
        self.economy = economy

    @property
    def _conn(self):
        return self.db.connection

    async def _ensure(self, user_id: int) -> None:
        await self.db._create_user_if_not_exists(user_id)

    async def _one(self, sql: str, params: tuple = ()):
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    # ---------------- Reads ----------------

    async def work_stats(self, user_id: int) -> dict:
        await self._ensure(user_id)
        row = await self._one(
            "SELECT * FROM user_work_stats WHERE user_id = ?", (user_id,)
        )
        return dict(row)

    async def bank_level(self, user_id: int) -> int:
        await self._ensure(user_id)
        row = await self._one(
            "SELECT bank_level FROM user_bank_stats WHERE user_id = ?", (user_id,)
        )
        return row[0] if row else 1

    async def equipped(self, user_id: int) -> dict[str, str | None]:
        await self._ensure(user_id)
        row = await self._one(
            "SELECT pickaxe, fishingrod FROM user_equipped_tools WHERE user_id = ?",
            (user_id,),
        )
        return (
            {"pickaxe": row[0], "fishingrod": row[1]}
            if row
            else dict.fromkeys(rules.TOOL_TYPES)
        )

    async def inventory_tools(self, user_id: int) -> list[str]:
        """Tools in the inventory (not counting the ones equipped)."""
        await self._ensure(user_id)
        async with self._conn.execute(
            "SELECT item_name FROM user_inventory WHERE user_id = ? AND quantity > 0",
            (user_id,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [r[0] for r in rows if rules.is_tool(r[0])]

    async def active_buffs(
        self, user_id: int, now: datetime | None = None
    ) -> dict[str, Buff]:
        await self._ensure(user_id)
        now = now or utcnow()
        # datetime() reads both the DB format and the ISO text older rows used.
        async with self._conn.execute(
            "SELECT buff_type, multiplier, expires_at FROM user_buffs "
            "WHERE user_id = ? AND datetime(expires_at) > datetime(?)",
            (user_id, to_db_time(now)),
        ) as cursor:
            rows = await cursor.fetchall()
        return {r[0]: Buff(r[1], _parse_time(r[2])) for r in rows}

    # ---------------- Work ----------------

    async def record_work(
        self,
        user_id: int,
        kind: WorkType,
        base_value: int,
        xp: int,
        tool_bonus_pct: float,
    ) -> WorkRecord:
        """Add XP (levelling up if due) and pay the wallet, in one transaction.

        Pay uses the level after this round's XP, as before.
        """
        await self._ensure(user_id)
        k = kind.value  # "mining" or "fishing", never user input
        async with self.db.transaction():
            row = await self._one(
                f"UPDATE user_work_stats SET total_{k} = total_{k} + 1, "
                f"total_{k}_value = total_{k}_value + ?, {k}_xp = {k}_xp + ? "
                f"WHERE user_id = ? RETURNING {k}_xp, {k}_level, {k}_next_level_xp",
                (base_value, xp, user_id),
            )
            new_xp, level, next_xp = row
            leveled_up = new_xp >= next_xp
            if leveled_up:
                level += 1
                next_xp = rules.next_level_xp(level)
                await self._conn.execute(
                    f"UPDATE user_work_stats SET {k}_level = ?, {k}_next_level_xp = ? "
                    "WHERE user_id = ?",
                    (level, next_xp, user_id),
                )
            earned = rules.pay(base_value, level, tool_bonus_pct)
            balance = await self.economy.credit_wallet(user_id, earned.total)
        return WorkRecord(level, new_xp, next_xp, leveled_up, earned, balance)

    # ---------------- Shop ----------------

    async def buy_bank_upgrade(self, user_id: int) -> tuple[int, int]:
        """Returns (price paid, new bank level)."""
        await self._ensure(user_id)
        async with self.db.transaction():
            level, cap = await self._one(
                "SELECT bank_level, bank_cap FROM user_bank_stats WHERE user_id = ?",
                (user_id,),
            )
            price = rules.bank_upgrade_price(level)
            await self.economy.debit_wallet(user_id, price)
            await self._conn.execute(
                "UPDATE user_bank_stats SET bank_level = ?, bank_cap = ? "
                "WHERE user_id = ?",
                (level + 1, cap + 500_000, user_id),
            )
        return price, level + 1

    async def buy_tool(self, user_id: int, key: str) -> int:
        data = rules.item(key)
        if data is None or not rules.is_tool(key):
            raise UnknownItem()
        await self._ensure(user_id)
        async with self.db.transaction():
            equipped = await self.equipped(user_id)
            if key in await self.inventory_tools(user_id) or key in equipped.values():
                raise AlreadyOwned(data["name"])
            await self.economy.debit_wallet(user_id, data["price"])
            await self._conn.execute(
                "INSERT INTO user_inventory (user_id, item_name, quantity) "
                "VALUES (?, ?, 1) ON CONFLICT(user_id, item_name) "
                "DO UPDATE SET quantity = quantity + 1",
                (user_id, key),
            )
        return data["price"]

    async def buy_buff(
        self, user_id: int, key: str, now: datetime | None = None
    ) -> datetime:
        """Returns when the buff runs out. A weaker buff can't replace a stronger one."""
        data = rules.item(key)
        if data is None or "buff_type" not in data:
            raise UnknownItem()
        await self._ensure(user_id)
        now = now or utcnow()
        expires_at = now + timedelta(minutes=data["duration"])
        async with self.db.transaction():
            current = (await self.active_buffs(user_id, now)).get(data["buff_type"])
            if current and _at_least_as_good(current.multiplier, data["multiplier"]):
                raise StrongerBuffActive(current.expires_at)
            await self.economy.debit_wallet(user_id, data["price"])
            await self._conn.execute(
                "INSERT INTO user_buffs (user_id, buff_type, multiplier, expires_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(user_id, buff_type) DO UPDATE SET "
                "multiplier = excluded.multiplier, expires_at = excluded.expires_at",
                (
                    user_id,
                    data["buff_type"],
                    data["multiplier"],
                    to_db_time(expires_at),
                ),
            )
        return expires_at

    # ---------------- Equip ----------------

    async def equip(self, user_id: int, key: str) -> str | None:
        """Equip a tool from the inventory. Returns the tool it replaced."""
        try:
            return await self.db.inventory_db.set_equipped_tool(
                user_id, rules.tool_type(key), key
            )
        except ValueError as e:
            raise NotOwned() from e


def _at_least_as_good(current: float, new: float) -> bool:
    """Most buffs are better above 1; steal resistance is better below 1."""
    if new < 1:
        return current <= new
    return current >= new
