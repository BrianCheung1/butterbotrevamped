"""/player: reading a player's whole record, and the owner's fixes to it.

Money fixes go through EconomyRepository (adjust, credit_wallet), so they're
written to the money ledger. Every other fix returns what it replaced, so it
can be undone.
"""

from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import from_db_time, parse_stored_time
from butterbot.core.database import DatabaseManager
from butterbot.features.economy import rules as economy_rules
from butterbot.features.economy.ledger import Reason
from butterbot.features.economy.repository import BankAccount, EconomyRepository
from butterbot.features.work import rules as work_rules

WORK_KINDS = ("mining", "fishing")


@dataclass(frozen=True)
class OpenBet:
    id: int
    game: str
    amount: int
    placed_at: datetime | None


@dataclass(frozen=True)
class WorkLevel:
    level: int
    xp: int
    next_xp: int


@dataclass(frozen=True)
class PlayerState:
    wallet: int
    bank: BankAccount
    streak: int
    best_streak: int
    last_daily: datetime | None
    work: dict[str, WorkLevel]  # "mining", "fishing"
    equipped: dict[str, str | None]  # "pickaxe", "fishingrod"
    tools: list[str]  # owned, equipped ones included
    titles: list[str]
    shown_title: str | None
    tickets_today: int
    free_today: int
    saved_tickets: int
    last_stole: datetime | None
    last_stolen: datetime | None
    open_bets: list[OpenBet]


def _time(text: str | None) -> datetime | None:
    return parse_stored_time(text) if text else None


class PlayerRepository:
    def __init__(self, db: DatabaseManager, economy: EconomyRepository) -> None:
        self.db = db
        self.economy = economy

    @property
    def _conn(self):
        return self.db.connection

    async def _one(self, sql: str, params: tuple = ()):
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def _all(self, sql: str, params: tuple = ()):
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchall()

    # ---------------- Reading ----------------

    async def load(self, user_id: int, draw_date: str) -> PlayerState:
        await self.db._create_user_if_not_exists(user_id)
        wallet, streak, best, last_daily = await self._one(
            "SELECT balance, daily_streak, best_daily_streak, last_daily_at "
            "FROM users WHERE user_id = ?",
            (user_id,),
        )
        work_row = await self._one(
            "SELECT mining_level, mining_xp, mining_next_level_xp, fishing_level, "
            "fishing_xp, fishing_next_level_xp FROM user_work_stats WHERE user_id = ?",
            (user_id,),
        )
        pickaxe, rod = await self._one(
            "SELECT pickaxe, fishingrod FROM user_equipped_tools WHERE user_id = ?",
            (user_id,),
        )
        inventory = [
            name
            for (name,) in await self._all(
                "SELECT item_name FROM user_inventory "
                "WHERE user_id = ? AND quantity > 0",
                (user_id,),
            )
            if work_rules.is_tool(name)
        ]
        titles = await self._all(
            "SELECT title_key, shown FROM user_titles WHERE user_id = ? "
            "ORDER BY bought_at",
            (user_id,),
        )
        tickets = await self._one(
            "SELECT tickets, free_tickets FROM lottery_tickets "
            "WHERE draw_date = ? AND user_id = ?",
            (draw_date, user_id),
        )
        saved = await self._one(
            "SELECT saved FROM lottery_saved_tickets WHERE user_id = ?", (user_id,)
        )
        stole, stolen = await self._one(
            "SELECT last_stole_from_other_at, last_stolen_from_at "
            "FROM user_steal_stats WHERE user_id = ?",
            (user_id,),
        )
        bets = await self._all(
            "SELECT id, game, amount, placed_at FROM open_bets WHERE user_id = ? "
            "ORDER BY id",
            (user_id,),
        )
        equipped = {"pickaxe": pickaxe, "fishingrod": rod}
        return PlayerState(
            wallet=wallet,
            bank=await self.economy.bank(user_id),
            streak=streak or 0,
            best_streak=best or 0,
            last_daily=from_db_time(last_daily),
            work={
                kind: WorkLevel(*work_row[i * 3 : i * 3 + 3])
                for i, kind in enumerate(WORK_KINDS)
            },
            equipped=equipped,
            tools=[t for t in equipped.values() if t] + inventory,
            titles=[key for key, _ in titles],
            shown_title=next((key for key, on in titles if on), None),
            tickets_today=tickets[0] if tickets else 0,
            free_today=tickets[1] if tickets else 0,
            saved_tickets=saved[0] if saved else 0,
            last_stole=_time(stole),
            last_stolen=_time(stolen),
            open_bets=[
                OpenBet(id, game, amount, _time(at)) for id, game, amount, at in bets
            ],
        )

    # ---------------- Fixes ----------------

    async def set_bank_level(self, user_id: int, level: int) -> tuple[int, int]:
        """Set the bank's level and its space to match. Returns the old
        (level, cap). The balance stays, even above the new space."""
        async with self.db.transaction():
            old = await self._one(
                "SELECT bank_level, bank_cap FROM user_bank_stats WHERE user_id = ?",
                (user_id,),
            )
            await self.restore_bank_level(
                user_id, level, economy_rules.bank_cap(level), inside=True
            )
        return old[0], old[1]

    async def restore_bank_level(
        self, user_id: int, level: int, cap: int, inside: bool = False
    ) -> None:
        sql = (
            "UPDATE user_bank_stats SET bank_level = ?, bank_cap = ? WHERE user_id = ?"
        )
        if inside:
            await self._conn.execute(sql, (level, cap, user_id))
            return
        async with self.db.transaction():
            await self._conn.execute(sql, (level, cap, user_id))

    async def set_streak(self, user_id: int, streak: int, best: int) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "UPDATE users SET daily_streak = ?, best_daily_streak = ? "
                "WHERE user_id = ?",
                (streak, best, user_id),
            )

    async def set_work_level(self, user_id: int, kind: str, value: WorkLevel) -> None:
        if kind not in WORK_KINDS:  # the column names come from here
            raise ValueError(kind)
        async with self.db.transaction():
            await self._conn.execute(
                f"UPDATE user_work_stats SET {kind}_level = ?, {kind}_xp = ?, "
                f"{kind}_next_level_xp = ? WHERE user_id = ?",
                (value.level, value.xp, value.next_xp, user_id),
            )

    async def give_tool(self, user_id: int, key: str, equip_as: str | None) -> None:
        """Add a tool to the inventory, or equip it straight away (undo of a
        removal that unequipped it)."""
        async with self.db.transaction():
            if equip_as in work_rules.TOOL_TYPES:
                await self._conn.execute(
                    f"UPDATE user_equipped_tools SET {equip_as} = ? WHERE user_id = ?",
                    (key, user_id),
                )
                return
            await self._conn.execute(
                "INSERT INTO user_inventory (user_id, item_name, quantity) "
                "VALUES (?, ?, 1) ON CONFLICT(user_id, item_name) "
                "DO UPDATE SET quantity = 1",
                (user_id, key),
            )

    async def remove_tool(self, user_id: int, key: str) -> str | None:
        """Take a tool away. Returns the slot it was equipped in, if it was."""
        async with self.db.transaction():
            await self._conn.execute(
                "DELETE FROM user_inventory WHERE user_id = ? AND item_name = ?",
                (user_id, key),
            )
            for slot in work_rules.TOOL_TYPES:
                cursor = await self._conn.execute(
                    f"UPDATE user_equipped_tools SET {slot} = NULL "
                    f"WHERE user_id = ? AND {slot} = ?",
                    (user_id, key),
                )
                if cursor.rowcount:
                    return slot
        return None

    async def give_title(self, user_id: int, key: str, now: str) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "INSERT OR IGNORE INTO user_titles (user_id, title_key, shown, "
                "bought_at) VALUES (?, ?, 0, ?)",
                (user_id, key, now),
            )

    async def remove_title(self, user_id: int, key: str) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "DELETE FROM user_titles WHERE user_id = ? AND title_key = ?",
                (user_id, key),
            )

    async def steal_times(self, user_id: int) -> tuple[str | None, str | None]:
        """As stored: (last stole, last stolen from)."""
        return tuple(
            await self._one(
                "SELECT last_stole_from_other_at, last_stolen_from_at "
                "FROM user_steal_stats WHERE user_id = ?",
                (user_id,),
            )
        )

    async def set_steal_times(
        self, user_id: int, stole: str | None, stolen: str | None
    ) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "UPDATE user_steal_stats SET last_stole_from_other_at = ?, "
                "last_stolen_from_at = ? WHERE user_id = ?",
                (stole, stolen, user_id),
            )

    async def refund_bet(self, user_id: int, bet_id: int) -> OpenBet | None:
        """Give an open bet back. None if it was settled meanwhile."""
        async with self.db.transaction():
            row = await self._one(
                "DELETE FROM open_bets WHERE id = ? AND user_id = ? "
                "RETURNING id, game, amount, placed_at",
                (bet_id, user_id),
            )
            if row is None:
                return None
            await self.economy.credit_wallet(
                user_id, row[2], Reason.REFUND, note=row[1]
            )
        return OpenBet(row[0], row[1], row[2], _time(row[3]))
