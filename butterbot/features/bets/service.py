"""Opening, staking on and settling bets. Whoever opened a bet (or a mod)
posts its result; the job only gives back the bets nobody settled."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from butterbot.core.clock import utcnow
from butterbot.features.bets import rules
from butterbot.features.bets.repository import Bet, BetRepository
from butterbot.features.bets.rules import Result
from butterbot.features.economy import rules as economy_rules
from butterbot.features.economy.errors import EconomyError


class TooManyBets(EconomyError):
    def __init__(self) -> None:
        super().__init__(
            f"This server already has {rules.OPEN_LIMIT} bets waiting for a "
            "result. Wait for one to finish."
        )


class TooManyOfYours(EconomyError):
    def __init__(self) -> None:
        super().__init__(
            f"You already have {rules.PER_PERSON} bets waiting for a result. "
            "Post their results (Bet tools on each card) before opening another."
        )


class OwnGame(EconomyError):
    def __init__(self) -> None:
        super().__init__("It's your game: you can only bet on yourself to **Win**.")


class OwnBet(EconomyError):
    def __init__(self) -> None:
        super().__init__(
            "You opened this bet and post its result, so you can't bet on it."
        )


@dataclass(frozen=True)
class Closed:
    """A bet the job (or a mod) closed, for the cog to redraw its card."""

    bet: Bet
    result: Result


class BetService:
    def __init__(
        self,
        repo: BetRepository,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.repo = repo
        self.clock = clock

    async def open(
        self,
        guild_id: int,
        channel_id: int,
        by: int,
        puuid: str = "",
        player: str = "",
        minutes: int | None = None,
        question: str | None = None,
        answers: dict[str, str] | None = None,
    ) -> Bet:
        """A Valorant bet (puuid and player) or a question bet (question and
        answers)."""
        await self.check_can_open(guild_id, by)
        now = self.clock()
        closes = now + timedelta(minutes=rules.window(minutes))
        return await self.repo.open(
            guild_id, channel_id, by, puuid, player, now, closes, question, answers
        )

    async def check_can_open(self, guild_id: int, by: int) -> None:
        """Refused past the server's and the person's waiting bets."""
        waiting = await self.repo.open_in(guild_id)
        if len(waiting) >= rules.OPEN_LIMIT:
            raise TooManyBets()
        if sum(b.created_by == by for b in waiting) >= rules.PER_PERSON:
            raise TooManyOfYours()

    async def place(
        self, bet_id: int, user_id: int, side: str, text: str, own: bool = False
    ) -> int:
        """Stake a typed amount (5k, 50%, all) from the wallet; returns the
        wallet after. `own`: they're the player, so only the good side."""
        bet = await self.repo.get(bet_id)
        if bet is not None and bet.created_by == user_id:
            raise OwnBet()
        if own and side != rules.GOOD_SIDE:
            raise OwnGame()
        wallet = await self.repo.economy.wallet(user_id)
        amount = economy_rules.parse_amount(text, wallet)
        return await self.repo.place(bet_id, user_id, side, amount, self.clock)

    async def give_back_forgotten(self) -> list[Closed]:
        """Give back every bet nobody settled within GIVE_BACK_AFTER of
        betting closing."""
        closed = []
        for bet in await self.repo.waiting():
            if self.clock() - bet.closes_at < rules.GIVE_BACK_AFTER:
                continue
            why = "No one posted a result in time"
            if done := await self._close(bet.id, None, why=why):
                closed.append(done)
        return closed

    async def cancel(self, bet_id: int, by_name: str) -> Closed | None:
        """Every stake back (a remake, a dodge); None if already closed."""
        return await self._close(bet_id, None, note=f"Cancelled by {by_name}")

    def can_settle(self, bet: Bet) -> bool:
        """A result once betting has closed (on time, or closed early)."""
        return bet.status == rules.Status.OPEN and not bet.taking(self.clock())

    async def close_betting(self, bet_id: int) -> Bet | None:
        """Stop taking stakes now (the answer is about to be known)."""
        if not await self.repo.close_betting(bet_id, self.clock()):
            return None
        return await self.repo.get(bet_id)

    async def settle(self, bet_id: int, winner: str, by_name: str) -> Closed | None:
        """The right answer: its stakes share the pot. None while betting is
        open, or once it's closed."""
        return await self._close(
            bet_id, winner, note=f"Settled by {by_name}", once_closed=True
        )

    async def _close(
        self,
        bet_id: int,
        winner: str | None,
        note: str | None = None,
        why: str | None = None,
        once_closed: bool = False,
    ) -> Closed | None:
        done = await self.repo.close(bet_id, winner, self.clock, note, why, once_closed)
        return Closed(*done) if done else None
