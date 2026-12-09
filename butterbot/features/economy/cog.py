"""Slash commands for wallets, the bank and daily rewards.

The commands only read options, call EconomyService and format the reply.
Refusals (not enough money, already claimed, ...) are raised as EconomyError
and answered in cog_app_command_error.
"""

import os
from datetime import UTC, datetime, time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core.uptime import HEARTBEAT_EVERY
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.rules import PERCENTS
from butterbot.features.economy.service import EconomyService
from logger import setup_logger
from utils.channels import broadcast_embed_to_guilds
from utils.checks import is_owner_or_mod_check
from utils.embed_builders import build_bank_embed, build_transaction_embed
from utils.formatting import format_number

logger = setup_logger("Economy")

DEV_GUILD_ID = int(os.getenv("DEV_GUILD_ID"))

PERCENT_CHOICES = [app_commands.Choice(name=p, value=p) for p in PERCENTS]


class Economy(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.economy: EconomyService = bot.economy

    async def cog_load(self) -> None:
        self.heartbeat.start()
        self.streak_reminders.start()
        self.daily_interest.start()

    async def cog_unload(self) -> None:
        self.heartbeat.cancel()
        self.streak_reminders.cancel()
        self.daily_interest.cancel()

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        original = getattr(error, "original", error)
        if not isinstance(original, EconomyError):
            return  # the bot's global handler deals with it
        interaction.extras["error_handled"] = True
        if interaction.response.is_done():
            await interaction.edit_original_response(
                content=original.message, embed=None
            )
        else:
            await interaction.response.send_message(original.message)

    async def _in_blackjack(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id not in self.bot.active_blackjack_players:
            return False
        await interaction.response.send_message(
            "❌ You are in a Blackjack game! Please finish that first.", ephemeral=True
        )
        return True

    # ---------------- Wallet ----------------

    @app_commands.command(
        name="balance", description="Check your balance or someone else's."
    )
    @app_commands.describe(user="The user to check the balance of.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def balance(
        self, interaction: discord.Interaction, user: discord.User = None
    ):
        user = user or interaction.user
        embed = discord.Embed(
            title=f"{user.name}'s Balance",
            description=f"💰 ${format_number(await self.economy.wallet(user.id))}",
            color=discord.Color.green(),
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="set-balance", description="Set a user's balance. (Admin only)"
    )
    @app_commands.check(is_owner_or_mod_check)
    @app_commands.guilds(DEV_GUILD_ID)
    async def set_balance(
        self, interaction: discord.Interaction, user: discord.User, amount: int
    ):
        if amount < 0:
            await interaction.response.send_message(
                "Amount must be positive.", ephemeral=True
            )
            return
        await self.economy.set_wallet(user.id, amount)
        logger.info(
            f"[ADMIN_SET_BALANCE] {interaction.user.id} set {user.id} to {amount}"
        )
        await interaction.response.send_message(
            f"✅ Set {user.mention}'s balance to ${format_number(amount)}."
        )

    @app_commands.command(name="give", description="Give another player money")
    @app_commands.describe(amount="The amount to give")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def give(
        self,
        interaction: discord.Interaction,
        user: discord.User,
        amount: app_commands.Range[int, 1, None],
    ):
        if await self._in_blackjack(interaction):
            return
        if user.id == interaction.user.id:
            await interaction.response.send_message(
                "❌ You can't perform this action on yourself!", ephemeral=True
            )
            return
        if user.bot:
            await interaction.response.send_message(
                "❌ You can't perform this action on bots!", ephemeral=True
            )
            return

        await interaction.response.defer()
        await self.economy.give(interaction.user.id, user.id, amount)
        logger.info(f"[GIVE] {interaction.user.id} -> {user.id}: {amount}")
        await interaction.edit_original_response(
            content=f"✅ You've successfully given ${format_number(amount)} to {user.mention}!"
        )

    # ---------------- Daily ----------------

    @app_commands.command(name="daily", description="Claim your daily reward.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def daily(self, interaction: discord.Interaction):
        claim = await self.economy.claim_daily(interaction.user.id)
        logger.info(
            f"[DAILY] {interaction.user.id}: {claim.total}, streak {claim.streak}"
        )
        embed = discord.Embed(
            title="Daily Reward",
            description=(
                f"Claimed your daily reward of ${format_number(claim.total)}!\n"
                f"Daily base: ${format_number(claim.base)}\n"
                f"Bonus: ${format_number(claim.bonus)}\n"
                f"Streak: {claim.streak} day(s)\n"
                f"Your new balance is ${format_number(claim.balance)}."
            ),
            color=discord.Color.green(),
        )
        await interaction.response.send_message(embed=embed)

    @tasks.loop(hours=1)
    async def streak_reminders(self):
        for user_id, streak in await self.economy.due_reminders():
            try:
                user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
                await user.send(
                    f"⏰ Hey! Your daily streak of {streak} day(s) is about to break. "
                    "Claim your daily reward within the next day to keep it going!"
                )
                logger.info(f"Sent daily streak reminder to {user.name} ({user_id})")
            except discord.Forbidden:
                logger.warning(f"Cannot DM user {user_id}; DMs might be closed.")
            except discord.HTTPException as e:
                logger.error(f"Error sending streak reminder to {user_id}: {e}")
                continue
            # Marked even when DMs are closed, so the bot doesn't retry every hour.
            await self.economy.mark_reminded(user_id)

    @streak_reminders.before_loop
    async def _before_reminders(self):
        await self.bot.wait_until_ready()

    @tasks.loop(seconds=HEARTBEAT_EVERY.total_seconds())
    async def heartbeat(self):
        await self.economy.uptime.beat()

    # ---------------- Bank ----------------

    @app_commands.command(name="bank-balance", description="Check your bank balance.")
    async def bank_balance(
        self, interaction: discord.Interaction, user: discord.User | None = None
    ):
        user = user or interaction.user
        account = await self.economy.bank(user.id)
        embed = build_bank_embed(
            user,
            {"bank_cap": account.cap, "bank_level": account.level},
            account.balance,
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="deposit", description="Deposit money into your bank.")
    @app_commands.describe(
        amount="Amount to deposit (choose one option or specify your own amount)",
        action="Deposit option (all, half, 25%)",
    )
    @app_commands.choices(action=PERCENT_CHOICES)
    async def deposit(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[int, 1, None] | None = None,
        action: app_commands.Choice[str] | None = None,
    ):
        if await self._in_blackjack(interaction):
            return
        await interaction.response.defer()
        moved = await self.economy.deposit(
            interaction.user.id, amount, action.value if action else None
        )
        logger.info(f"[DEPOSIT] {interaction.user.id}: {moved.amount}")
        await interaction.edit_original_response(
            embed=build_transaction_embed(
                "Deposit", moved.amount, moved.bank, moved.wallet
            )
        )

    @app_commands.command(name="withdraw", description="Withdraw money from your bank.")
    @app_commands.describe(
        amount="Amount to withdraw (choose one option or specify your own amount)",
        action="Withdrawal option (all, half, 25%)",
    )
    @app_commands.choices(action=PERCENT_CHOICES)
    async def withdraw(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[int, 1, None] | None = None,
        action: app_commands.Choice[str] | None = None,
    ):
        if await self._in_blackjack(interaction):
            return
        await interaction.response.defer()
        moved = await self.economy.withdraw(
            interaction.user.id, amount, action.value if action else None
        )
        logger.info(f"[WITHDRAW] {interaction.user.id}: {moved.amount}")
        await interaction.edit_original_response(
            embed=build_transaction_embed(
                "Withdrawal", moved.amount, moved.bank, moved.wallet
            )
        )

    @tasks.loop(time=time(0, 0, tzinfo=UTC))
    async def daily_interest(self):
        count = await self.economy.apply_interest()
        logger.info(f"💸 Daily interest applied for {count} users.")
        embed = discord.Embed(
            title="💸 Interest has been applied to all active bank accounts!",
            description=f"A total of {count} users have received their interest for the day.",
            color=discord.Color.green(),
            timestamp=datetime.now(UTC),
        )
        await broadcast_embed_to_guilds(self.bot, "interest_channel_id", embed)

    @daily_interest.before_loop
    async def _before_interest(self):
        await self.bot.wait_until_ready()


async def setup(bot) -> None:
    await bot.add_cog(Economy(bot))
