"""/player: a player's record, and owner fixes that can be previewed and undone.

A fix is built first as a preview (what changes, from what to what, and why)
and only runs when the owner confirms. Running it returns how to undo it.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import to_db_time, utcnow
from butterbot.core.embeds import money, plural
from butterbot.features.economy import rules as economy_rules
from butterbot.features.economy import titles
from butterbot.features.economy.ledger import WALLET
from butterbot.features.economy.repository import LedgerEntry
from butterbot.features.lottery import rules as lottery_rules
from butterbot.features.player import rules
from butterbot.features.player.repository import (
    PlayerRepository,
    PlayerState,
    WorkLevel,
)
from butterbot.features.riot.service import LinkError, LinkService
from butterbot.features.work import rules as work_rules

Undo = Callable[[], Awaitable[None]]


@dataclass
class Fix:
    """A previewed change to one player."""

    user_id: int
    by: int
    title: str  # "Adjust wallet"
    before: str
    after: str
    reason: str
    run: Callable[[], Awaitable[Undo | None]]  # returns the undo, if it has one


def item_name(key: str) -> str:
    """A tool or title key as it reads in the shop."""
    if key.startswith(titles.PREFIX):
        title = titles.from_shop_key(key)
        return title.label if title else key
    return work_rules.tool_display_name(key)


def fixable_items() -> list[str]:
    """Every tool and title the Items fix can give or take, as shop keys."""
    return [key for key, _ in work_rules.all_items() if work_rules.is_tool(key)] + [
        t.shop_key for t in titles.TITLES.values()
    ]


class PlayerService:
    def __init__(
        self,
        repo: PlayerRepository,
        clock: Callable[[], datetime] = utcnow,
        links: LinkService | None = None,
    ) -> None:
        self.repo = repo
        self.clock = clock
        self.links = links  # Riot account links (/link)

    async def state(self, user_id: int) -> PlayerState:
        return await self.repo.load(user_id, lottery_rules.draw_date(self.clock()))

    async def history(self, user_id: int, limit: int = 20) -> list[LedgerEntry]:
        return await self.repo.economy.history(user_id, limit)

    # ---------------- Fixes ----------------

    async def money(
        self, user_id: int, account: str, text: str, by: int, reason: str
    ) -> Fix:
        """'+5k', '-5k' or '1m' for a wallet or bank. Applied as the
        difference, so money the player earns meanwhile isn't lost."""
        reason = rules.reason_text(reason)
        state = await self.state(user_id)
        current = state.wallet if account == WALLET else state.bank.balance
        target = rules.new_amount(text, current)
        change = target - current
        if change == 0:
            raise rules.BadInput(f"That's already {money(current)}.")
        economy = self.repo.economy

        async def run() -> Undo:
            await economy.adjust(user_id, account, change, by, reason)

            async def undo() -> None:
                await economy.adjust(user_id, account, -change, by, f"Undo: {reason}")

            return undo

        where = "wallet" if account == WALLET else "bank"
        return Fix(
            user_id, by, f"Adjust {where}", money(current), money(target), reason, run
        )

    async def bank_level(self, user_id: int, text: str, by: int, reason: str) -> Fix:
        reason = rules.reason_text(reason)
        level = rules.whole_number(
            text, 1, economy_rules.MAX_BANK_LEVEL, "The bank level"
        )
        bank = (await self.state(user_id)).bank

        async def run() -> Undo:
            old_level, old_cap = await self.repo.set_bank_level(user_id, level)

            async def undo() -> None:
                await self.repo.restore_bank_level(user_id, old_level, old_cap)

            return undo

        return Fix(
            user_id,
            by,
            "Set bank level",
            f"Level {bank.level} ({money(bank.cap)} space)",
            f"Level {level} ({money(economy_rules.bank_cap(level))} space)",
            reason,
            run,
        )

    async def streak(self, user_id: int, text: str, by: int, reason: str) -> Fix:
        reason = rules.reason_text(reason)
        streak = rules.whole_number(text, 0, rules.MAX_STREAK, "The streak")
        state = await self.state(user_id)
        old = (state.streak, state.best_streak)

        async def run() -> Undo:
            await self.repo.set_streak(user_id, streak, max(old[1], streak))

            async def undo() -> None:
                await self.repo.set_streak(user_id, *old)

            return undo

        return Fix(
            user_id,
            by,
            "Set daily streak",
            plural(old[0], "day"),
            plural(streak, "day"),
            reason,
            run,
        )

    async def work_level(
        self, user_id: int, kind: str, text: str, by: int, reason: str
    ) -> Fix:
        """Sets the level, with XP at the start of it."""
        reason = rules.reason_text(reason)
        level = rules.whole_number(text, 1, rules.MAX_WORK_LEVEL, "The level")
        old = (await self.state(user_id)).work[kind]
        new = WorkLevel(level, work_rules.xp_for_level(level))

        async def run() -> Undo:
            await self.repo.set_work_level(user_id, kind, new)

            async def undo() -> None:
                await self.repo.set_work_level(user_id, kind, old)

            return undo

        return Fix(
            user_id,
            by,
            f"Set {kind} level",
            f"Level {old.level} ({old.xp:,} XP)",
            f"Level {level} ({new.xp:,} XP)",
            reason,
            run,
        )

    async def toggle_item(self, user_id: int, key: str, by: int, reason: str) -> Fix:
        """Give the tool or title if they don't have it, else take it away."""
        reason = rules.reason_text(reason)
        if key not in fixable_items():
            raise rules.BadInput("That isn't a tool or title.")
        state = await self.state(user_id)
        name = item_name(key)
        is_title = key.startswith(titles.PREFIX)
        title_key = key.removeprefix(titles.PREFIX)
        owned = title_key in state.titles if is_title else key in state.tools
        stamp = to_db_time(self.clock())

        async def give(equip_as: str | None = None) -> None:
            if is_title:
                await self.repo.give_title(user_id, title_key, stamp)
            else:
                await self.repo.give_tool(user_id, key, equip_as)

        async def take() -> str | None:
            if is_title:
                await self.repo.remove_title(user_id, title_key)
                return None
            return await self.repo.remove_tool(user_id, key)

        async def run() -> Undo:
            if owned:
                slot = await take()

                async def undo() -> None:
                    await give(slot)

                return undo
            await give()
            return take

        return Fix(
            user_id,
            by,
            "Take away an item" if owned else "Give an item",
            f"Owns {name}" if owned else f"Doesn't own {name}",
            f"Doesn't own {name}" if owned else f"Owns {name}",
            reason,
            run,
        )

    async def clear_cooldowns(self, user_id: int, by: int, reason: str) -> Fix:
        reason = rules.reason_text(reason)
        old = await self.repo.steal_times(user_id)
        if old == (None, None):
            raise rules.BadInput("They have no steal cooldown or protection to clear.")

        async def run() -> Undo:
            await self.repo.set_steal_times(user_id, None, None)

            async def undo() -> None:
                await self.repo.set_steal_times(user_id, *old)

            return undo

        return Fix(
            user_id,
            by,
            "Clear steal cooldowns",
            "Steal cooldown and protection as they are",
            "Both cleared",
            reason,
            run,
        )

    async def riot_link(self, user_id: int, text: str, by: int, reason: str) -> Fix:
        """Link the player's Riot account ("name#tag", looked up now) or, with
        "-", unlink it. Undo puts the old link back."""
        reason = rules.reason_text(reason)
        if self.links is None:
            raise rules.BadInput("Riot links aren't set up.")
        old = await self.links.get(user_id)
        unlink = text.strip() in ("-", "")
        if unlink and old is None:
            raise rules.BadInput("They haven't linked a Riot account.")
        try:
            new = None if unlink else await self.links.find(user_id, text, "")
        except LinkError as e:
            raise rules.BadInput(str(e)) from e
        if new and old and new.riot_id == old.riot_id:
            raise rules.BadInput(f"They're already linked to {old.riot_id}.")
        links = self.links

        async def run() -> Undo:
            if new is None:
                await links.unlink(user_id)
            else:
                await links.save(new)

            async def undo() -> None:
                if old is None:
                    await links.unlink(user_id)
                else:
                    await links.save(old)

            return undo

        return Fix(
            user_id,
            by,
            "Riot account",
            old.riot_id if old else "Not linked",
            new.riot_id if new else "Not linked",
            reason,
            run,
        )

    async def refund_bet(self, user_id: int, bet_id: int, by: int, reason: str) -> Fix:
        """Give back a bet a crash left open. It can't be undone: the game it
        belonged to is gone."""
        reason = rules.reason_text(reason)
        bet = next(
            (b for b in (await self.state(user_id)).open_bets if b.id == bet_id), None
        )
        if bet is None:
            raise rules.BadInput("That bet isn't open any more.")

        async def run() -> None:
            if await self.repo.refund_bet(user_id, bet_id) is None:
                raise rules.BadInput("That bet was settled meanwhile.")
            return None

        return Fix(
            user_id,
            by,
            "Refund a stuck bet",
            f"{money(bet.amount)} open on {bet.game}",
            f"{money(bet.amount)} back in the wallet",
            reason,
            run,
        )
