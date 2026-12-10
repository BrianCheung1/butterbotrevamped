"""Plays roll, slots and blackjack for real money.

Every game takes the stake first (place_bet) and pays back stake plus winnings
at the end (settle), so spending money mid-game can't cancel a loss.
"""

import random
from dataclasses import dataclass, field

from butterbot.features.economy import rules as money
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.gambling import rules
from butterbot.features.gambling.blackjack import BlackjackGame
from butterbot.features.gambling.repository import GamblingRepository
from butterbot.features.gambling.rules import GameEventType


@dataclass
class Round:
    """A finished game: what was bet, what changed and the balances around it."""

    bet: int
    net: int
    balance: int
    stats: dict

    @property
    def prev_balance(self) -> int:
        return self.balance - self.net

    @property
    def win(self) -> bool | None:
        return True if self.net > 0 else False if self.net < 0 else None


@dataclass
class RollRound(Round):
    player: int = 0
    dealer: int = 0
    history: list[dict] = field(default_factory=list)


@dataclass
class SlotsRound(Round):
    outcome: rules.SlotsOutcome | None = None


@dataclass
class BlackjackTable:
    """An open blackjack game and the bet that pays for it."""

    user_id: int
    bet_id: int
    game: BlackjackGame


class GamblingService:
    def __init__(
        self,
        repository: GamblingRepository,
        economy: EconomyRepository,
        rng: random.Random | None = None,
    ) -> None:
        self.repo = repository
        self.economy = economy
        self.rng = rng or random.SystemRandom()

    async def resolve_bet(
        self, user_id: int, amount: int | None, percent: str | None, game: str
    ) -> int:
        wallet = await self.economy.wallet(user_id)
        return money.resolve_amount(amount, percent, wallet, option=game)

    async def check_bet(self, user_id: int, amount: int) -> int:
        """For Play Again: the same amount checks as a new command."""
        return money.check_affordable(amount, await self.economy.wallet(user_id))

    # ---------------- Roll and slots ----------------

    async def play_roll(self, user_id: int, bet: int) -> RollRound:
        bet_id, _ = await self.repo.place_bet(user_id, "roll", bet)
        player, dealer = rules.roll(self.rng)
        net = rules.roll_net(player, dealer, bet)
        result = rules.roll_result(player, dealer)
        win = {"win": True, "loss": False, "tie": None}[result]
        balance = await self.repo.settle(
            bet_id, user_id, bet + net, GameEventType.ROLL, win, bet,
            roll=(player, dealer, result, bet),
        )  # fmt: skip
        return RollRound(
            bet, net, balance, await self.repo.stats(user_id),
            player, dealer, await self.repo.roll_history(user_id),
        )  # fmt: skip

    async def play_slots(self, user_id: int, bet: int) -> SlotsRound:
        bet_id, _ = await self.repo.place_bet(user_id, "slots", bet)
        outcome = rules.judge_slots(rules.spin(self.rng))
        net = outcome.net(bet)
        stat_amount = bet * outcome.multiplier if outcome.won else bet
        balance = await self.repo.settle(
            bet_id, user_id, bet + net, GameEventType.SLOTS, outcome.won, stat_amount
        )
        return SlotsRound(bet, net, balance, await self.repo.stats(user_id), outcome)

    # ---------------- Blackjack ----------------

    async def start_blackjack(self, user_id: int, bet: int) -> BlackjackTable:
        bet_id, _ = await self.repo.place_bet(user_id, "blackjack", bet)
        table = BlackjackTable(user_id, bet_id, BlackjackGame(bet, self.rng))
        if table.game.natural:
            table.game.settle_natural()
        return table

    async def raise_stake(self, table: BlackjackTable) -> None:
        """Take the extra stake for a double down or split. Raises InsufficientFunds."""
        await self.repo.add_to_bet(table.bet_id, table.user_id, table.game.extra_cost)

    async def settle_blackjack(self, table: BlackjackTable) -> Round:
        """Pay out a finished game."""
        game = table.game
        net = game.net
        win = True if net > 0 else False if net < 0 else None
        balance = await self.repo.settle(
            table.bet_id, table.user_id, game.staked + net,
            GameEventType.BLACKJACK, win, abs(net),
        )  # fmt: skip
        return Round(
            game.original_bet, net, balance, await self.repo.stats(table.user_id)
        )

    async def forfeit_blackjack(self, table: BlackjackTable) -> int:
        """Timed out: everything on the table is lost. Returns the amount lost."""
        lost = table.game.staked
        await self.repo.settle(
            table.bet_id, table.user_id, 0, GameEventType.BLACKJACK, False, lost
        )
        return lost

    async def refund_open_bets(self) -> int:
        return await self.repo.refund_open_bets()
