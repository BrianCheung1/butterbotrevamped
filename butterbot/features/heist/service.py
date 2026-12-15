"""Heists: who's in, taking bets, and paying out.

Who is in a heist lives in memory, but every bet is in the database, so a
restart refunds it.
"""

import asyncio
import itertools
import random
from dataclasses import dataclass, field

from butterbot.core.logger import setup_logger
from butterbot.features.economy.rules import parse_number
from butterbot.features.heist import rules
from butterbot.features.heist.errors import (
    AlreadyInHeist,
    AlreadyJoined,
    AlreadyStartedOne,
    BadBet,
    HeistStarted,
)
from butterbot.features.heist.repository import HeistRepository

logger = setup_logger("Heist")
_ids = itertools.count(1)


@dataclass
class Heist:
    creator_id: int
    id: int = field(default_factory=lambda: next(_ids))
    bets: dict[int, tuple[int, int]] = field(
        default_factory=dict
    )  # user -> (bet id, amount)
    open: bool = True
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def pot(self) -> int:
        return sum(bet for _, bet in self.bets.values())

    @property
    def chance(self) -> float:
        """Each member's escape chance with the crew so far."""
        return rules.win_chance(rules.crew_size([b for _, b in self.bets.values()]))


@dataclass(frozen=True)
class HeistResult:
    user_id: int
    bet: int
    won: bool


class HeistService:
    def __init__(self, repo: HeistRepository, rng: random.Random | None = None) -> None:
        self.repo = repo
        self.rng = rng or random.Random()
        self.players: set[int] = set()  # in any heist
        self.creators: set[int] = set()
        self._join_lock = asyncio.Lock()  # one join at a time across heists

    async def wallet(self, user_id: int) -> int:
        return await self.repo.economy.wallet(user_id)

    def start(self, creator_id: int) -> Heist:
        if creator_id in self.players:
            raise AlreadyInHeist()
        if creator_id in self.creators:
            raise AlreadyStartedOne()
        self.creators.add(creator_id)
        return Heist(creator_id)

    def check_can_join(self, heist: Heist, user_id: int) -> None:
        if not heist.open:
            raise HeistStarted()
        if user_id in heist.bets:
            raise AlreadyJoined()
        if user_id in self.players:
            raise AlreadyInHeist()

    async def join(self, heist: Heist, user_id: int, bet_text: str) -> int:
        """Take the bet and add the player. Returns the bet."""
        async with self._join_lock, heist.lock:
            self.check_can_join(heist, user_id)
            bet = parse_number(bet_text)
            if bet is None:
                raise BadBet()
            if bet <= 0:
                raise BadBet("❌ Bet must be more than 0.")
            bet_id = await self.repo.place(user_id, bet)
            heist.bets[user_id] = (bet_id, bet)
            self.players.add(user_id)
        return bet

    async def call_off(self, heist: Heist) -> None:
        """Refund every bet, e.g. when the cog is unloaded mid-countdown."""
        try:
            async with heist.lock:
                heist.open = False
            for user_id, (bet_id, bet) in heist.bets.items():
                try:
                    await self.repo.refund(bet_id, user_id, bet)
                except Exception:
                    logger.exception(f"Couldn't refund heist bet {bet_id}")
        finally:
            self._release(heist)

    def _release(self, heist: Heist) -> None:
        for user_id in heist.bets:
            self.players.discard(user_id)
        self.creators.discard(heist.creator_id)

    async def finish(self, heist: Heist) -> list[HeistResult]:
        """Close the heist, roll for each player and settle their bets."""
        results = []
        try:
            async with heist.lock:
                heist.open = False
            chance = heist.chance
            for user_id, (bet_id, bet) in heist.bets.items():
                won = self.rng.random() <= chance
                try:
                    await self.repo.settle(bet_id, user_id, won, bet)
                except Exception:
                    # The bet stays in open_bets and is refunded on restart.
                    logger.exception(f"Couldn't settle heist bet {bet_id}")
                    continue
                results.append(HeistResult(user_id, bet, won))
        finally:
            self._release(heist)
        return results
