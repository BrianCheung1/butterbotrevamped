"""Steal actions. The cog calls these; money moves in the repository."""

import random
from datetime import datetime

from butterbot.features.steal.repository import StealOutcome, StealRepository


class StealService:
    def __init__(self, repo: StealRepository, rng: random.Random | None = None) -> None:
        self.repo = repo
        self.rng = rng or random.Random()

    async def check_cooldowns(self, thief_id: int, target_id: int) -> None:
        await self.repo.check_cooldowns(thief_id, target_id)

    async def check_balances(self, thief_id: int, target_id: int) -> None:
        await self.repo.check_balances(thief_id, target_id)

    async def steal(self, thief_id: int, target_id: int) -> StealOutcome:
        return await self.repo.steal(thief_id, target_id, self.rng)

    async def protected(self) -> list[tuple[int, datetime]]:
        return await self.repo.recently_stolen_from()
