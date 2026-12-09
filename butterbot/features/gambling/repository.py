"""Bets and game stats in the database.

A bet's stake leaves the wallet when it's placed and is recorded in open_bets.
Settling pays back stake plus winnings, removes the open bet and updates the
stats, all in one transaction. Open bets left by a restart are refunded.
"""

from butterbot.features.economy.repository import EconomyRepository
from constants.game_config import GameEventType
from database import DatabaseManager


class BetAlreadySettled(Exception):
    """The bet was paid out already, e.g. a timeout raced the last click."""


class GamblingRepository:
    def __init__(self, db: DatabaseManager, economy: EconomyRepository) -> None:
        self.db = db
        self.economy = economy

    @property
    def _conn(self):
        return self.db.connection

    async def place_bet(self, user_id: int, game: str, amount: int) -> tuple[int, int]:
        """Take the stake. Returns (bet_id, wallet after)."""
        await self.db._create_user_if_not_exists(user_id)
        async with self.db.transaction():
            wallet = await self.economy.debit_wallet(user_id, amount)
            async with self._conn.execute(
                "INSERT INTO open_bets (user_id, game, amount) VALUES (?, ?, ?) RETURNING id",
                (user_id, game, amount),
            ) as cursor:
                bet_id = (await cursor.fetchone())[0]
        return bet_id, wallet

    async def add_to_bet(self, bet_id: int, user_id: int, amount: int) -> int:
        """Take more stake for an open bet (double down, split). Returns wallet after."""
        async with self.db.transaction():
            wallet = await self.economy.debit_wallet(user_id, amount)
            await self._conn.execute(
                "UPDATE open_bets SET amount = amount + ? WHERE id = ?",
                (amount, bet_id),
            )
        return wallet

    async def settle(
        self,
        bet_id: int,
        user_id: int,
        payout: int,
        event: GameEventType,
        win: bool | None,
        stat_amount: int,
        roll: tuple[int, int, str, int] | None = None,
    ) -> int:
        """Pay out and record the game. Returns the wallet after.

        `roll` is (player, dealer, result, bet) for the roll history.
        """
        async with self.db.transaction():
            async with self._conn.execute(
                "DELETE FROM open_bets WHERE id = ? RETURNING id", (bet_id,)
            ) as cursor:
                if await cursor.fetchone() is None:
                    raise BetAlreadySettled(bet_id)
            wallet = await self.economy.credit_wallet(user_id, payout)
            await self.db.game_db.set_user_game_stats(user_id, event, win, stat_amount)
            if roll is not None:
                player, dealer, result, bet = roll
                await self.db.game_db.log_roll_history(
                    user_id, player, dealer, result, bet
                )
        return wallet

    async def refund_open_bets(self) -> int:
        """Give back every stake that was never settled. Returns how many."""
        async with self.db.transaction():
            async with self._conn.execute(
                "DELETE FROM open_bets RETURNING user_id, amount"
            ) as cursor:
                rows = await cursor.fetchall()
            for user_id, amount in rows:
                await self.economy.credit_wallet(user_id, amount)
        return len(rows)

    async def stats(self, user_id: int) -> dict:
        raw = await self.db.game_db.get_user_game_stats(user_id)
        return dict(raw["game_stats"])

    async def roll_history(self, user_id: int) -> list[dict]:
        return await self.db.game_db.get_roll_history(user_id)
