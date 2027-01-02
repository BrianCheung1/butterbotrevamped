"""The Activity's daily games (decision 0020): plays a move in today's run,
saves it, and draws up the boards."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from butterbot.core.clock import utcnow
from butterbot.core.places import placed
from butterbot.features.dailygames import rules
from butterbot.features.dailygames.blackjack_run import BlackjackRun, Refused
from butterbot.features.dailygames.repository import ScoreRepository

PERIODS = ("today", "week")
STREAK_LOOKBACK = 400  # days read back for the streak of days played


@dataclass(frozen=True)
class Played:
    run: BlackjackRun
    finished: bool  # this move ended the run


class DailyGamesService:
    def __init__(
        self, repo: ScoreRepository, now: Callable[[], datetime] = utcnow
    ) -> None:
        self.repo, self.now = repo, now
        self.key: bytes | None = None  # set by the Activity from its secret
        # A lock per player with a move on its way, and how many moves use it.
        self._locks: dict[int, list] = {}

    def use_secret(self, secret: str) -> None:
        self.key = rules.deal_key(secret)

    def _replay(self, day: str, actions: list[str]) -> BlackjackRun:
        """A saved run, rebuilt from its moves. A move that no longer fits (the
        rules changed since) ends the replay there, so the run can go on."""
        if self.key is None:
            raise RuntimeError("the daily deals need the Activity's secret")
        run = BlackjackRun(self.key, day)
        for action in actions:
            try:
                run.apply(action)
            except Refused:
                break
        return run

    async def _day(self, user_id: int) -> str:
        """The day the player's run counts for: today, or yesterday in the
        first minutes after midnight when yesterday's run is still open."""
        now = self.now()
        today = rules.day_of(now)
        if rules.in_grace(now):
            yesterday = rules.previous_day(today)
            saved = await self.repo.get(rules.BLACKJACK, yesterday, user_id)
            if saved is not None and saved.score is None and saved.actions:
                return yesterday
        return today

    async def blackjack(self, user_id: int) -> BlackjackRun:
        """The player's run as it stands (a new one if they haven't started)."""
        day = await self._day(user_id)
        saved = await self.repo.get(rules.BLACKJACK, day, user_id)
        return self._replay(day, saved.actions if saved else [])

    async def play(self, user_id: int, name: str, action: str) -> Played:
        """Make a move in the player's run and save it. Raises Refused."""
        held = self._locks.setdefault(user_id, [asyncio.Lock(), 0])
        held[1] += 1
        try:
            async with held[0]:  # two tabs can't play one move twice
                return await self._play(user_id, name, action)
        finally:
            held[1] -= 1
            if held[1] == 0:
                del self._locks[user_id]  # no other move waits on it

    async def _play(self, user_id: int, name: str, action: str) -> Played:
        day = await self._day(user_id)
        saved = await self.repo.get(rules.BLACKJACK, day, user_id)
        run = self._replay(day, saved.actions if saved else [])
        if run.done:
            raise Refused("You've played today's run. A new deal comes at midnight.")
        run.apply(action)
        score = run.chips if run.done else None
        await self.repo.save(
            rules.BLACKJACK, day, user_id, name[:64], run.actions, score
        )
        return Played(run, run.done)

    async def board(
        self,
        period: str,
        members: set[int] | None,
        user_id: int,
        day: str | None = None,
    ) -> list[dict]:
        """A board's rows (a day's chips, or its week's total), best first:
        the top BOARD_SIZE and the player's own row below them. `members`:
        only these players (a server's), or None for everyone. `day`: today
        unless given."""
        day = day or rules.day_of(self.now())
        first = rules.week_start(day) if period == "week" else day
        scores = await self.repo.totals(rules.BLACKJACK, first, day)
        rows = [
            {
                "user_id": s.user_id,
                "name": s.name,
                "score": s.score,
                "days": s.days,
                "you": s.user_id == user_id,
            }
            for s in scores
            if members is None or s.user_id in members
        ]
        placed(rows, lambda row: row["score"])
        shown = rows[: rules.BOARD_SIZE]
        shown += [r for r in rows[rules.BOARD_SIZE :] if r["you"]]
        return shown

    async def streak(self, user_id: int) -> int:
        days = await self.repo.finished_days(rules.BLACKJACK, user_id, STREAK_LOOKBACK)
        return rules.streak(days, rules.day_of(self.now()))

    async def place_on(
        self, day: str, user_id: int, members: set[int] | None
    ) -> int | None:
        """The player's place on a day's board, for their result post."""
        rows = await self.board("today", members, user_id, day)
        return next((r["place"] for r in rows if r["you"]), None)
