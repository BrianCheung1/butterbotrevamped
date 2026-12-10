"""Slash commands for wallets, the bank and daily rewards.

The commands only read options, call EconomyService and format the reply.
Refusals (not enough money, already claimed, ...) are raised as EconomyError
and answered in cog_app_command_error.
"""

import os
from datetime import UTC, time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import embeds
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.embeds import error_embed
from butterbot.core.logger import setup_logger
from butterbot.core.uptime import HEARTBEAT_EVERY
from butterbot.features.economy import views
from butterbot.features.economy.errors import AlreadyClaimed, EconomyError
from butterbot.features.economy.hints import refusal_embed
from butterbot.features.economy.service import EconomyService
from butterbot.features.lottery import views as lottery_views

logger = setup_logger("Economy")

DEV_GUILD_ID = int(os.getenv("DEV_GUILD_ID"))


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
        embed = await refusal_embed(
            self.bot.economy.repo, interaction.user.id, original
        )
        if interaction.response.is_done():
            await interaction.edit_original_response(
                content=None, embed=embed, view=None
            )
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _in_blackjack(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id not in self.bot.active_blackjack_players:
            return False
        await interaction.response.send_message(
            embed=error_embed("You're in a Blackjack game! Finish that first."),
            ephemeral=True,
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
        profile = await self.economy.profile(user.id)
        await interaction.response.send_message(
            embed=views.profile_embed(user, profile)
        )

    @app_commands.command(
        name="title", description="Choose the title shown next to your name."
    )
    async def title(self, interaction: discord.Interaction) -> None:
        owned, shown = await self.economy.repo.titles(interaction.user.id)
        if not owned:
            await interaction.response.send_message(
                embed=views.no_titles_embed(), ephemeral=True
            )
            return
        await interaction.response.send_message(
            embed=embeds.info(
                "🏷️ Your title", description="Choose which title shows, or none."
            ),
            view=views.TitlePicker(self.economy, interaction.user.id, owned, shown),
            ephemeral=True,
        )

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
                embed=error_embed("Amount must be positive."), ephemeral=True
            )
            return
        await self.economy.set_wallet(user.id, amount)
        logger.info(
            f"[ADMIN_SET_BALANCE] {interaction.user.id} set {user.id} to {amount}"
        )
        await interaction.response.send_message(
            embed=views.set_balance_embed(user, amount)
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
                embed=error_embed("You can't give money to yourself!"), ephemeral=True
            )
            return
        if user.bot:
            await interaction.response.send_message(
                embed=error_embed("You can't give money to bots!"), ephemeral=True
            )
            return

        await interaction.response.defer()
        mine, theirs = await self.economy.give(interaction.user.id, user.id, amount)
        logger.info(f"[GIVE] {interaction.user.id} -> {user.id}: {amount}")
        await interaction.edit_original_response(
            embed=views.give_embed(interaction.user, user, amount, mine, theirs)
        )

    # ---------------- Daily ----------------

    @app_commands.command(name="daily", description="Claim your daily reward.")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def daily(self, interaction: discord.Interaction):
        user_id = interaction.user.id
        lottery = getattr(self.bot, "lottery", None)
        try:
            claim = await self.economy.claim_daily(user_id)
        except AlreadyClaimed as e:
            # Not a bare error: show where they stand, privately.
            profile = await self.economy.profile(user_id)
            embed = views.already_claimed_embed(interaction.user, e.next_reset, profile)
            if lottery is not None:
                new = await lottery.catch_up_daily_ticket(user_id)
                status = await lottery.status(user_id)
                embed.add_field(
                    name="🎟️ Lottery",
                    value=lottery_views.daily_line(status, new=new),
                    inline=False,
                )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return
        logger.info(f"[DAILY] {user_id}: {claim.total}, streak {claim.streak}")
        embed = views.daily_embed(interaction.user, claim)
        if lottery is not None:
            status = await lottery.daily_ticket(user_id)
            embed.add_field(
                name="🎟️ Lottery", value=lottery_views.daily_line(status), inline=False
            )
        await interaction.response.send_message(embed=embed)

    @tasks.loop(hours=1)
    async def streak_reminders(self):
        for user_id, streak in await self.economy.due_reminders():
            try:
                user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
                await user.send(embed=views.streak_reminder_embed(streak))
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

    @app_commands.command(name="bank", description="Deposit and withdraw money.")
    @app_commands.describe(user="Look at someone else's bank instead")
    async def bank(
        self, interaction: discord.Interaction, user: discord.User | None = None
    ):
        user = user or interaction.user
        wallet = await self.economy.wallet(user.id)
        bank = await self.economy.bank(user.id)
        if user.id != interaction.user.id:
            await interaction.response.send_message(
                embed=views.bank_embed(user, wallet, bank)
            )
            return
        panel = views.BankPanel(
            self.economy,
            user,
            wallet,
            bank,
            busy=lambda user_id: user_id in self.bot.active_blackjack_players,
        )
        await interaction.response.send_message(embed=panel.embed(), view=panel)
        panel.message = await interaction.original_response()

    @tasks.loop(time=time(0, 0, tzinfo=UTC))
    async def daily_interest(self):
        count = await self.economy.apply_interest()
        logger.info(f"💸 Daily interest applied for {count} users.")
        await self.bot.channels.broadcast(
            self.bot, "interest_channel_id", views.interest_embed(count)
        )

    @daily_interest.before_loop
    async def _before_interest(self):
        await self.bot.wait_until_ready()


async def setup(bot) -> None:
    await bot.add_cog(Economy(bot))
