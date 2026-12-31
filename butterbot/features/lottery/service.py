"""Lottery actions: what the panel shows, buying tickets, the /daily ticket,
and the midnight draw."""

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from butterbot.core.clock import from_db_time, utcnow
from butterbot.features.economy.rules import next_reset
from butterbot.features.lottery import rules
from butterbot.features.lottery.repository import (
    Activity,
    Draw,
    Entry,
    LotteryRepository,
)


@dataclass(frozen=True)
class LotteryStatus:
    draw_date: str
    entries: list[Entry]
    user_id: int
    wallet: int
    jackpot: int
    draws_at: datetime
    last: Draw | None
    saved: int = 0  # free tickets saved for later

    @property
    def mine(self) -> Entry:
        return next(
            (e for e in self.entries if e.user_id == self.user_id),
            Entry(self.user_id, 0, 0),
        )

    @property
    def tickets(self) -> int:
        return sum(e.tickets for e in self.entries)

    @property
    def players(self) -> int:
        return len(self.entries)

    @property
    def paid_tickets(self) -> int:
        return sum(e.paid for e in self.entries)

    @property
    def from_tickets(self) -> int:
        """What tonight's tickets have added to the jackpot."""
        return rules.jackpot_cut(self.paid_tickets)

    @property
    def carried(self) -> int:
        """What the jackpot was before tonight's tickets: the starting amount,
        or what rolled over from last night."""
        return self.jackpot - self.from_tickets

    @property
    def rolled_over(self) -> bool:
        return self.last is not None and not self.last.winners

    @property
    def chance(self) -> float:
        """The chance one of my tickets hits tonight."""
        return rules.chance(self.mine.tickets)

    @property
    def chance_anyone(self) -> float:
        """The chance anyone hits tonight."""
        return rules.chance(self.tickets)


@dataclass(frozen=True)
class DrawResult:
    draw: Draw
    jackpot_now: int  # what the next draw's jackpot is


class LotteryService:
    def __init__(
        self,
        repo: LotteryRepository,
        rng: random.Random | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.repo = repo
        self.rng = rng or random.Random()
        self.clock = clock

    async def prune_activity(self) -> int:
        """Keep the last KEEP_ACTIVITY_DAYS draws' activity; returns rows dropped."""
        keep_from = self.clock() - timedelta(days=rules.KEEP_ACTIVITY_DAYS)
        return await self.repo.prune_activity(rules.draw_date(keep_from))

    async def status(self, user_id: int) -> LotteryStatus:
        now = self.clock()
        date = rules.draw_date(now)
        return LotteryStatus(
            draw_date=date,
            entries=await self.repo.entries(date),
            user_id=user_id,
            wallet=await self.repo.economy.wallet(user_id),
            jackpot=await self.repo.jackpot(),
            draws_at=next_reset(now),
            last=await self.repo.last_draw(),
            saved=await self.repo.saved_tickets(user_id),
        )

    async def raise_to_start(self) -> None:
        """Lift a jackpot that's below JACKPOT_START plus tonight's ticket cut up
        to that, so raising the start reaches tonight's draw and keeps what
        tonight's tickets added."""
        entries = await self.repo.entries(rules.draw_date(self.clock()))
        cut = rules.jackpot_cut(sum(entry.paid for entry in entries))
        await self.repo.raise_jackpot(rules.JACKPOT_START + cut)

    async def jackpot(self) -> int:
        """Tonight's jackpot, as the panel shows it."""
        return await self.repo.jackpot()

    async def buy(self, user_id: int, count: int) -> tuple[int, int]:
        """(tickets bought for today's draw, wallet after)."""
        now = self.clock()
        return await self.repo.buy(user_id, count, rules.draw_date(now), now)

    async def daily_ticket(self, user_id: int) -> LotteryStatus:
        """Save the free /daily ticket for later; returns the draw's status."""
        await self.repo.save_free_ticket(user_id, rules.draw_date(self.clock()))
        return await self.status(user_id)

    async def use_free(self, user_id: int, count: int) -> int:
        """Put saved free tickets into today's draw; returns how many went in."""
        now = self.clock()
        return await self.repo.use_free_tickets(
            user_id, count, rules.draw_date(now), now
        )

    async def jackpot_winners(self) -> list[tuple[str, int, int]]:
        return await self.repo.jackpot_winners()

    async def activity(self) -> list[Activity]:
        """The latest purchases and free tickets used in today's draw."""
        return await self.repo.activity(rules.draw_date(self.clock()))

    async def catch_up_daily_ticket(self, user_id: int) -> bool:
        """Give today's free ticket to someone who claimed /daily without getting
        it (before the lottery existed, say). True if one was given."""
        now = self.clock()
        state = await self.repo.economy.daily_state(user_id)
        claimed = from_db_time(state.last_claim) if state.last_claim else None
        if claimed is None or claimed.date() != now.date():
            return False
        return await self.repo.save_free_ticket(user_id, rules.draw_date(now))

    async def draw_due(self) -> list[DrawResult]:
        """Hold every draw whose day has ended, including ones missed while the
        bot was offline. Safe to call any time: each draw happens once."""
        now = self.clock()
        held = []
        for date in await self.repo.undrawn(before=rules.draw_date(now)):
            entries = await self.repo.entries(date)
            if not entries:
                continue
            hits = rules.winning_tickets(
                [(e.user_id, e.tickets) for e in entries], self.rng
            )
            draw = await self.repo.settle(date, entries, hits, now)
            if draw is not None:
                held.append(DrawResult(draw, await self.repo.jackpot()))
        return held
