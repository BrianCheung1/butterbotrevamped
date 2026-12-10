"""Lottery actions: what the panel shows, buying tickets, and the midnight draw."""

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import utcnow
from butterbot.features.economy.rules import next_reset
from butterbot.features.lottery import rules
from butterbot.features.lottery.repository import Draw, LotteryRepository


@dataclass(frozen=True)
class LotteryStatus:
    draw_date: str
    tickets: int  # sold for this draw, by everyone
    players: int
    mine: int
    wallet: int
    draws_at: datetime
    last: Draw | None

    @property
    def pot(self) -> int:
        return rules.pot(self.tickets)

    @property
    def chance(self) -> float:
        return rules.chance(self.mine, self.tickets)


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

    async def status(self, user_id: int) -> LotteryStatus:
        now = self.clock()
        date = rules.draw_date(now)
        entries = await self.repo.entries(date)
        mine = next((t for u, t in entries if u == user_id), 0)
        return LotteryStatus(
            draw_date=date,
            tickets=sum(t for _, t in entries),
            players=len(entries),
            mine=mine,
            wallet=await self.repo.economy.wallet(user_id),
            draws_at=next_reset(now),
            last=await self.repo.last_draw(),
        )

    async def buy(self, user_id: int, count: int) -> tuple[int, int]:
        """(tickets held for today's draw, wallet after)."""
        return await self.repo.buy(user_id, count, rules.draw_date(self.clock()))

    async def draw_due(self) -> list[Draw]:
        """Hold every draw whose day has ended, including ones missed while the
        bot was offline. Safe to call any time: each draw happens once."""
        now = self.clock()
        held = []
        for date in await self.repo.undrawn(before=rules.draw_date(now)):
            entries = await self.repo.entries(date)
            if not entries:
                continue
            winner = rules.pick_winner(entries, self.rng)
            draw = await self.repo.settle(date, winner, entries, now)
            if draw is not None:
                held.append(draw)
        return held
