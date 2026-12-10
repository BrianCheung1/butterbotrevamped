"""Plays roll, slots and blackjack for real money.

Every game takes the stake first (place_bet) and pays back stake plus winnings
at the end (settle), so spending money mid-game can't cancel a loss.
"""

import random
from dataclasses import dataclass, field

from butterbot.core.embeds import money as fmt
from butterbot.features.economy import rules as money
from butterbot.features.economy.errors import (
    EconomyError,
    LastBetTooBig,
    NothingAvailable,
)
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.gambling import rules
from butterbot.features.gambling.blackjack import BlackjackGame
from butterbot.features.gambling.records import Progress
from butterbot.features.gambling.repository import GamblingRepository
from butterbot.features.gambling.rules import GameEventType

DEFAULT_BET = 1_000  # a first game with no amount typed


def plain(message: str) -> str:
    """An error message as plain text, short enough for a choice label."""
    text = message.replace("**", "").replace("`", "")
    return text if len(text) <= 100 else text[:99] + "…"


@dataclass
class Round:
    """A finished game: what was bet, what changed and the balances around it."""

    bet: int
    net: int
    balance: int
    stats: dict
    progress: Progress = field(default_factory=Progress)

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

    async def resolve_bet(self, user_id: int, text: str | int | None, game: str) -> int:
        """The bet for a typed amount, or the default when none was typed:
        the player's last bet on this game, else DEFAULT_BET (or the whole
        wallet when that's less)."""
        wallet = await self.economy.wallet(user_id)
        if text is not None:
            text = str(text)  # an int if Discord still has the old command
        if text is not None and text.strip():
            return money.parse_amount(text, wallet)
        last = await self.repo.last_bet(user_id, game)
        if last is None:
            if wallet <= 0:
                raise NothingAvailable()
            return min(DEFAULT_BET, wallet)
        if last > wallet:
            raise LastBetTooBig(last, wallet)
        return money.check_affordable(last, wallet)

    async def suggestions(
        self, user_id: int, game: str, typed: str
    ) -> list[tuple[str, str]]:
        """(label, value) choices for the amount box: what was typed, then the
        last bet, 25%, 50% and all in, each with what it comes to now."""
        wallet = await self.economy.wallet(user_id)
        out: list[tuple[str, str]] = []
        typed = typed.strip()
        if typed:
            try:
                amount = money.parse_amount(typed, wallet)
                out.append((f"Bet {fmt(amount)}", typed))
            except EconomyError as e:
                out.append((plain(e.message), typed))
        if wallet <= 0:
            return out or [("Your wallet is empty", "0")]
        last = await self.repo.last_bet(user_id, game)
        if last is not None and last <= wallet:
            out.append((f"🔁 Last bet — {fmt(last)}", str(last)))
        elif last is None:
            first = min(DEFAULT_BET, wallet)
            out.append((f"Default — {fmt(first)}", str(first)))
        for percent in (25, 50):
            amount = wallet * percent // 100
            if amount > 0:
                out.append((f"{percent}% — {fmt(amount)}", f"{percent}%"))
        out.append((f"💰 All in — {fmt(wallet)}", "all"))
        return out[:25]

    # ---------------- Roll and slots ----------------

    async def play_roll(self, user_id: int, bet: int) -> RollRound:
        bet_id, _ = await self.repo.place_bet(user_id, "roll", bet)
        player, dealer = rules.roll(self.rng)
        net = rules.roll_net(player, dealer, bet)
        result = rules.roll_result(player, dealer)
        win = {"win": True, "loss": False, "tie": None}[result]
        balance, progress = await self.repo.settle(
            bet_id, user_id, bet + net, GameEventType.ROLL, win, bet,
            roll=(player, dealer, result, bet),
        )  # fmt: skip
        return RollRound(
            bet, net, balance, await self.repo.stats(user_id), progress,
            player, dealer, await self.repo.roll_history(user_id),
        )  # fmt: skip

    async def play_slots(self, user_id: int, bet: int) -> SlotsRound:
        bet_id, _ = await self.repo.place_bet(user_id, "slots", bet)
        outcome = rules.judge_slots(rules.spin(self.rng))
        net = outcome.net(bet)
        stat_amount = bet * outcome.multiplier if outcome.won else bet
        balance, progress = await self.repo.settle(
            bet_id, user_id, bet + net, GameEventType.SLOTS, outcome.won, stat_amount
        )
        stats = await self.repo.stats(user_id)
        return SlotsRound(bet, net, balance, stats, progress, outcome)

    # ---------------- Blackjack ----------------

    async def start_blackjack(self, user_id: int, bet: int) -> BlackjackTable:
        bet_id, _ = await self.repo.place_bet(user_id, "blackjack", bet)
        table = BlackjackTable(user_id, bet_id, BlackjackGame(bet, self.rng))
        if table.game.ends_at_deal:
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
        balance, progress = await self.repo.settle(
            table.bet_id, table.user_id, game.staked + net,
            GameEventType.BLACKJACK, win, abs(net),
        )  # fmt: skip
        stats = await self.repo.stats(table.user_id)
        return Round(game.staked, net, balance, stats, progress)

    async def refund_open_bets(self) -> int:
        return await self.repo.refund_open_bets()
