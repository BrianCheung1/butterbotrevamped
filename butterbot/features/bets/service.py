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
            "result. Wait for one to finish (see them with `/bet list`)."
        )


class TooManyOfYours(EconomyError):
    def __init__(self) -> None:
        super().__init__(
            f"You already have {rules.PER_PERSON} bets waiting for a result. "
            "Pick their winners (🏆 Pick winner on each card, found with `/bet list`) "
            "before opening another."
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
        question: str,
        answers: dict[str, str],
        minutes: int | None = None,
    ) -> Bet:
        await self.check_can_open(guild_id, by)
        now = self.clock()
        closes = now + timedelta(minutes=rules.window(minutes))
        return await self.repo.open(
            guild_id, channel_id, by, now, closes, question, answers
        )

    async def check_can_open(self, guild_id: int, by: int) -> None:
        """Refused past the server's and the person's waiting bets."""
        waiting = await self.repo.open_in(guild_id)
        if len(waiting) >= rules.OPEN_LIMIT:
            raise TooManyBets()
        if sum(b.created_by == by for b in waiting) >= rules.PER_PERSON:
            raise TooManyOfYours()

    async def place(self, bet_id: int, user_id: int, side: str, text: str) -> int:
        """Stake a typed amount (5k, 50%, all) from the wallet; returns the
        wallet after."""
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

    async def extend(self, bet_id: int, text: str) -> Bet | None:
        """Add the typed minutes to betting (rules.BadForm if they don't
        fit); None once betting has stopped."""
        bet, now = await self.repo.get(bet_id), self.clock()
        if bet is None or not bet.taking(now) or bet.reposted:
            return None
        left = (bet.closes_at - now).total_seconds() / 60
        since_open = (now - bet.opened_at).total_seconds() / 60
        extra = rules.parse_extra(text, left, since_open)
        closes_at = bet.closes_at + timedelta(minutes=extra)
        if not await self.repo.extend(bet_id, bet.closes_at, closes_at, now):
            return None
        return await self.repo.get(bet_id)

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
