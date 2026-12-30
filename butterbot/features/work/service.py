"""Work, shop and equip actions. The cog calls these; money moves in the repository."""

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import from_db_time, utcnow
from butterbot.features.economy import rules as economy_rules
from butterbot.features.economy import titles
from butterbot.features.work import rules
from butterbot.features.work.errors import LevelTooLow, NotOwned, UnknownItem
from butterbot.features.work.repository import WorkRecord, WorkRepository
from butterbot.features.work.rules import WorkType


@dataclass(frozen=True)
class WorkResult:
    kind: WorkType
    catch: rules.Catch
    record: WorkRecord
    tool: str | None
    daily_ready: bool = False  # /daily can be claimed: the result says so

    @property
    def prev_balance(self) -> int:
        return self.record.balance - self.record.pay.total


@dataclass(frozen=True)
class Purchase:
    key: str
    name: str
    price: int


class WorkService:
    def __init__(
        self,
        repo: WorkRepository,
        rng: random.Random | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.repo = repo
        self.rng = rng or random.Random()
        self.clock = clock

    # ---------------- Work ----------------

    async def work(self, user_id: int, kind: WorkType) -> WorkResult:
        catch = rules.roll_catch(kind, self.rng)
        tool = (await self.repo.equipped(user_id)).get(kind.tool_type)
        record = await self.repo.record_work(
            user_id, kind, catch.value, catch.xp, rules.tool_bonus(tool)
        )
        daily = await self.repo.economy.daily_state(user_id)
        ready = economy_rules.daily_ready(from_db_time(daily.last_claim), self.clock())
        return WorkResult(kind, catch, record, tool, ready)

    # ---------------- Shop ----------------

    async def bank_level(self, user_id: int) -> int:
        return await self.repo.bank_level(user_id)

    async def buy(self, user_id: int, key: str) -> Purchase:
        data = rules.item(key)
        if data is None:
            raise UnknownItem()
        if key == "bank_upgrade":
            price, _ = await self.repo.buy_bank_upgrade(user_id)
            return Purchase(key, data["name"], price)
        bought_title = titles.from_shop_key(key)
        if bought_title is not None:
            await self.repo.economy.buy_title(
                user_id, bought_title.key, bought_title.price
            )
            return Purchase(key, data["name"], bought_title.price)
        if rules.is_tool(key):
            stat = rules.TOOL_LEVEL_STAT[rules.tool_type(key)]
            level = (await self.repo.work_stats(user_id)).get(stat, 0)
            required = data.get("level_required", 0)
            if level < required:
                raise LevelTooLow(stat, required, level, data["name"])
            price = await self.repo.buy_tool(user_id, key)
            return Purchase(key, data["name"], price)
        raise UnknownItem()

    async def shop_state(self, user_id: int) -> rules.ShopState:
        stats = await self.repo.work_stats(user_id)
        equipped = await self.repo.equipped(user_id)
        owned_titles, shown_title = await self.repo.economy.titles(user_id)
        return rules.ShopState(
            wallet=await self.repo.economy.wallet(user_id),
            bank_level=await self.repo.bank_level(user_id),
            levels={
                stat: stats.get(stat, 1) for stat in rules.TOOL_LEVEL_STAT.values()
            },
            owned=frozenset(await self.repo.inventory_tools(user_id)),
            equipped=frozenset(key for key in equipped.values() if key),
            titles=frozenset(owned_titles),
            shown_title=shown_title,
        )

    async def recalculate_levels(self) -> int:
        return await self.repo.recalculate_levels()

    # ---------------- Equip ----------------

    async def owned_tools(self, user_id: int) -> list[str]:
        return await self.repo.inventory_tools(user_id)

    async def equip(self, user_id: int, typed: str) -> str:
        """Equip a tool by name, ignoring case. Returns the tool's stored key."""
        owned = {t.lower(): t for t in await self.repo.inventory_tools(user_id)}
        key = owned.get(typed.strip().lower())
        if key is None:
            raise NotOwned()
        data = rules.item(key)
        if data is not None:
            stat = rules.TOOL_LEVEL_STAT[rules.tool_type(key)]
            level = (await self.repo.work_stats(user_id)).get(stat, 0)
            required = data.get("level_required", 0)
            if level < required:
                raise LevelTooLow(stat, required, level, data["name"])
        await self.repo.equip(user_id, key)
        return key
