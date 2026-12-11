"""Heist bets go through the open_bets escrow, so a restart refunds them."""

from butterbot.core.database import DatabaseManager
from butterbot.features.economy.ledger import Reason
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.gambling.repository import BetAlreadySettled, GamblingRepository


class HeistRepository:
    def __init__(
        self, db: DatabaseManager, economy: EconomyRepository, bets: GamblingRepository
    ) -> None:
        self.db = db
        self.economy = economy
        self.bets = bets

    async def place(self, user_id: int, amount: int) -> int:
        """Take the bet. Returns the bet id."""
        bet_id, _ = await self.bets.place_bet(user_id, "heist", amount)
        return bet_id

    async def settle(self, bet_id: int, user_id: int, won: bool, amount: int) -> None:
        """Pay a winner twice their bet, and record the heist, in one transaction."""
        await self.db._create_user_if_not_exists(user_id)
        async with self.db.transaction():
            async with self.db.connection.execute(
                "DELETE FROM open_bets WHERE id = ? RETURNING id", (bet_id,)
            ) as cursor:
                if await cursor.fetchone() is None:
                    raise BetAlreadySettled(bet_id)
            await self.bets.records.record(
                user_id, "heist", amount, amount if won else -amount
            )
            if won:
                await self.economy.credit_wallet(
                    user_id, amount * 2, Reason.PAYOUT, note="heist"
                )
            await self.db.connection.execute(
                "INSERT OR IGNORE INTO user_heist_stats (user_id) VALUES (?)",
                (user_id,),
            )
            column = "total_loot_gained" if won else "total_loot_lost"
            outcome = "heists_won" if won else "heists_lost"
            await self.db.connection.execute(
                f"UPDATE user_heist_stats SET heists_joined = heists_joined + 1, "
                f"{outcome} = {outcome} + 1, {column} = {column} + ? WHERE user_id = ?",
                (amount, user_id),
            )

    async def refund(self, bet_id: int, user_id: int, amount: int) -> None:
        """Give a bet back (the heist was called off)."""
        async with self.db.transaction():
            async with self.db.connection.execute(
                "DELETE FROM open_bets WHERE id = ? RETURNING id", (bet_id,)
            ) as cursor:
                if await cursor.fetchone() is None:
                    raise BetAlreadySettled(bet_id)
            await self.economy.credit_wallet(
                user_id, amount, Reason.REFUND, note="heist"
            )
