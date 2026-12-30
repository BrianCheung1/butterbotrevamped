"""Opening, staking on and settling bets. Valorant games come from the
Valorant feature's `game_after` (bot.valorant), passed in by the cog."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from butterbot.core.clock import utcnow
from butterbot.features.bets import rules
from butterbot.features.bets.repository import Bet, BetRepository
from butterbot.features.bets.rules import Result
from butterbot.features.economy import rules as economy_rules
from butterbot.features.economy.errors import EconomyError
from butterbot.features.valorant.rules import parse_time

FindGame = Callable[[Bet], Awaitable[dict | None]]


class TooManyBets(EconomyError):
    def __init__(self) -> None:
        super().__init__(
            f"This server already has {rules.OPEN_LIMIT} bets waiting for their "
            "games. Wait for one to finish, or cancel one."
        )


class OwnGame(EconomyError):
    def __init__(self) -> None:
        super().__init__("It's your game: you can only bet on yourself to **Win**.")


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
        puuid: str,
        player: str,
        region: str,
        minutes: int | None = None,
    ) -> Bet:
        if len(await self.repo.open_in(guild_id)) >= rules.OPEN_LIMIT:
            raise TooManyBets()
        now = self.clock()
        closes = now + timedelta(minutes=rules.window(minutes))
        return await self.repo.open(
            guild_id, channel_id, by, puuid, player, region, now, closes
        )

    async def place(
        self, bet_id: int, user_id: int, side: str, text: str, own: bool = False
    ) -> int:
        """Stake a typed amount (5k, 50%, all) from the wallet; returns the
        wallet after. `own`: they're the player, so only the good side."""
        if own and side != rules.GOOD_SIDE:
            raise OwnGame()
        wallet = await self.repo.economy.wallet(user_id)
        amount = economy_rules.parse_amount(text, wallet)
        return await self.repo.place(bet_id, user_id, side, amount, self.clock())

    async def settle_due(self, find_game: FindGame) -> list[Closed]:
        """Settle every bet whose betting closed and whose game is over;
        give back the ones with no game after WAIT_LIMIT. A lookup that fails
        leaves its bet for the next run."""
        closed = []
        for bet in await self.repo.waiting():
            now = self.clock()
            if bet.taking(now):
                continue
            game = await find_game(bet)
            if game is None:
                if now - bet.closes_at >= rules.WAIT_LIMIT:
                    stakes = await self.repo.stakes(bet.id)
                    refunds = rules.pool(stakes, None, None).refunds
                    result = Result(None, {}, refunds, "No game was played in time")
                    done = await self._close(bet, result, now)
                    if done:
                        closed.append(done)
                continue
            winner, why = rules.outcome(game, bet.puuid)
            started = parse_time(game["started_at"])
            stakes = await self.repo.stakes(bet.id)
            result = rules.pool(stakes, winner, started)
            if why:
                result = Result(None, {}, result.refunds, why)
            elif not result.payouts and not result.why:
                late = "Every stake came after the game started"
                result = Result(winner, {}, result.refunds, late)
            done = await self._close(
                bet, result, now, game["id"], started,
                note=None if why else rules.score(game, bet.puuid),
            )  # fmt: skip
            if done:
                closed.append(done)
        return closed

    async def cancel(self, bet_id: int, by_name: str) -> Closed | None:
        bet = await self.repo.get(bet_id)
        if bet is None:
            return None
        result = rules.pool(await self.repo.stakes(bet_id), None, None)
        return await self._close(
            bet, Result(None, {}, result.refunds), self.clock(),
            note=f"Cancelled by {by_name}",
        )  # fmt: skip

    def can_settle_by_hand(self, bet: Bet) -> bool:
        """Only once the game should be over and the job hasn't read it: a
        mod can't pay out a game still being played."""
        return bet.closes_at + rules.HAND_SETTLE_AFTER <= self.clock()

    async def settle_by_hand(
        self, bet_id: int, winner: str, by_name: str
    ) -> Closed | None:
        """A mod's result, for when the game can't be read. Every stake
        counts: there's no game start to check them against."""
        bet = await self.repo.get(bet_id)
        if bet is None or not self.can_settle_by_hand(bet):
            return None  # the game may still be on: the result isn't known yet
        result = rules.pool(await self.repo.stakes(bet_id), winner, None)
        return await self._close(
            bet, result, self.clock(), note=f"Settled by {by_name}"
        )

    async def _close(
        self,
        bet: Bet,
        result: Result,
        now: datetime,
        match_id: str | None = None,
        started: datetime | None = None,
        note: str | None = None,
    ) -> Closed | None:
        if not result.payouts and result.why:  # given back: the reason first
            note = f"{result.why} • {note}" if note else result.why
        if not await self.repo.close(bet.id, result, now, match_id, started, note):
            return None
        return Closed(await self.repo.get(bet.id), result)
