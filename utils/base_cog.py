import discord
from discord.ext import commands

from logger import setup_logger
from utils.balance_helper import validate_amount
from utils.formatting import format_number

logger = setup_logger("BaseGameCog")


class BaseGameCog(commands.Cog):
    """
    Abstract base class for all game/economy cogs.
    Handles common patterns like blackjack conflicts, balance validation, deferred responses.
    """

    def __init__(self, bot):
        self.bot = bot

    # ============ BLACKJACK CHECKS ============

    async def check_blackjack_conflict(
        self, user_id: int, interaction: discord.Interaction
    ) -> bool:
        """
        Check if user is in a Blackjack game.
        Returns True if conflict exists (and sends error message), False otherwise.
        """
        if user_id not in self.bot.active_blackjack_players:
            return False

        await interaction.response.send_message(
            "❌ You are in a Blackjack game! Please finish that first.",
            ephemeral=True,
        )
        return True

    # ============ BALANCE VALIDATION ============

    async def validate_balance(
        self,
        user_id: int,
        amount: int,
        interaction: discord.Interaction,
        deferred: bool = False,
        balance: int = None,
    ) -> bool:
        """
        Validate that user has enough balance for the amount.

        Args:
            balance: If provided, skips DB call. If None, fetches from DB.
        """
        if balance is None:
            balance = await self.bot.database.user_db.get_balance(user_id)

        error = validate_amount(amount, balance)

        if error:
            send_method = (
                interaction.edit_original_response
                if deferred
                else interaction.response.send_message
            )
            await send_method(content=error)
            return False

        return True

    async def get_balance(self, user_id: int) -> int:
        """Fetch user's current balance."""
        return await self.bot.database.user_db.get_balance(user_id)

    async def deduct_balance(self, user_id: int, amount: int) -> int:
        """Deduct amount from user's balance. Returns new balance."""
        return await self.bot.database.user_db.increment_balance(user_id, -amount)

    async def add_balance(self, user_id: int, amount: int) -> int:
        """Add amount to user's balance. Returns new balance."""
        return await self.bot.database.user_db.increment_balance(user_id, amount)

    async def transfer_balance(
        self,
        from_user_id: int,
        to_user_id: int,
        amount: int,
        log_action: str = "TRANSFER",
    ) -> tuple[int, int]:
        """
        Transfer balance from one user to another atomically.

        Returns:
            (from_user_new_balance, to_user_new_balance)
        """
        # Use a single transaction for both operations
        async with self.bot.database.transaction():
            # Deduct from sender
            async with self.bot.database.connection.execute(
                """
                UPDATE users
                SET balance = balance + ?
                WHERE user_id = ? AND balance + ? >= 0
                RETURNING balance
                """,
                (-amount, from_user_id, -amount),
            ) as cursor:
                row = await cursor.fetchone()
                if row is None:
                    raise ValueError("Insufficient balance for transfer.")
                from_balance = row[0]

            # Add to recipient
            async with self.bot.database.connection.execute(
                """
                UPDATE users
                SET balance = balance + ?
                WHERE user_id = ?
                RETURNING balance
                """,
                (amount, to_user_id),
            ) as cursor:
                row = await cursor.fetchone()
                if row is None:
                    raise ValueError("Failed to add balance to recipient.")
                to_balance = row[0]

        self.log_transaction(from_user_id, log_action, amount, f"To: {to_user_id}")

        return from_balance, to_balance

    # ============ SELF-BOT CHECKS ============

    async def check_self_transaction(
        self, user_id: int, target_id: int, interaction: discord.Interaction
    ) -> bool:
        """
        Check if user is trying to transact with themselves.
        Returns True if conflict exists, False otherwise.
        """
        if user_id != target_id:
            return False

        await interaction.response.send_message(
            "❌ You can't perform this action on yourself!",
            ephemeral=True,
        )
        return True

    async def check_bot_target(
        self, user: discord.User, interaction: discord.Interaction
    ) -> bool:
        """
        Check if target is a bot.
        Returns True if target is bot, False otherwise.
        """
        if not user.bot:
            return False

        await interaction.response.send_message(
            "❌ You can't perform this action on bots!",
            ephemeral=True,
        )
        return True

    # ============ LOGGING/UTILITY ============

    def log_transaction(
        self, user_id: int, action: str, amount: int, details: str = ""
    ):
        """Log a transaction for debugging/auditing."""
        logger.info(
            f"[{action}] User {user_id} | Amount: ${format_number(amount)} | {details}"
        )

    async def notify_user(
        self, user_id: int, message: str, title: str = "Notification"
    ) -> bool:
        """
        Try to DM a user a notification.
        Returns True if successful, False otherwise.
        """
        try:
            user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
            embed = discord.Embed(
                title=title, description=message, color=discord.Color.blue()
            )
            await user.send(embed=embed)
            return True
        except discord.Forbidden:
            logger.warning(f"Cannot DM user {user_id}; DMs might be closed.")
            return False
        except Exception as e:
            logger.error(f"Error notifying user {user_id}: {e}")
            return False
