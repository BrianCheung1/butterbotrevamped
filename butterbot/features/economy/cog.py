"""Slash commands for wallets, the bank and daily rewards.

The commands only read options, call EconomyService and format the reply.
Refusals (not enough money, already claimed, ...) are raised as EconomyError
and answered in cog_app_command_error.
"""

from datetime import UTC, time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import embeds
from butterbot.core.embeds import money
from butterbot.core.layout import Still
from butterbot.core.logger import setup_logger
from butterbot.core.replies import NO_PINGS, refuse
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.core.uptime import HEARTBEAT_EVERY
from butterbot.features.economy import hints, rules, views
from butterbot.features.economy.errors import AlreadyClaimed, EconomyError
from butterbot.features.economy.hints import EconomyRefusals, refuse_economy_error
from butterbot.features.economy.rules import IN_BLACKJACK
from butterbot.features.economy.service import EconomyService, Profile
from butterbot.features.lottery import views as lottery_views

logger = setup_logger("Economy")


def _lottery_section(embed: discord.Embed, status, new: bool) -> None:
    """The /daily card's lottery part, in its own section under the streak."""
    embed.add_field(
        name=lottery_views.DAILY_TITLE,
        value=lottery_views.daily_line(status, new=new),
        inline=False,
    )


class Economy(EconomyRefusals, commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.economy: EconomyService = bot.economy
        # Right-click a member, Apps, Give money: a form for the amount, then /give.
        self.give_menu_item = app_commands.ContextMenu(
            name="Give money",
            callback=self.give_menu,
            allowed_contexts=app_commands.AppCommandContext(
                guild=True, private_channel=True
            ),
        )

    async def cog_load(self) -> None:
        self.bot.tree.add_command(self.give_menu_item)
        # reminders sent before a restart: their Claim daily buttons still work
        self.bot.add_view(views.StreakReminder(self._claim_from_reminder))
        start_jobs(self.bot, self.heartbeat, self.streak_reminders, self.daily_interest)

    async def give_menu(self, interaction: discord.Interaction, user: discord.User):
        wallet = await self.economy.wallet(interaction.user.id)

        async def give(submitted: discord.Interaction, text: str) -> None:
            try:
                await self.give.callback(self, submitted, user, text)
            except EconomyError as e:  # a form's errors skip the cog's handler
                await refuse_economy_error(self.economy.repo, submitted, e)

        await interaction.response.send_modal(
            views.AmountModal(
                f"Give money to {user.display_name}"[:45],
                f"In your wallet: {money(wallet)}",
                give,
            )
        )

    async def cog_unload(self) -> None:
        self.bot.tree.remove_command(
            self.give_menu_item.name, type=self.give_menu_item.type
        )
        self.heartbeat.cancel()
        self.streak_reminders.cancel()
        self.daily_interest.cancel()

    async def _in_blackjack(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id not in self.bot.active_blackjack_players:
            return False
        await refuse(interaction, IN_BLACKJACK)
        return True

    # ---------------- Wallet ----------------

    @app_commands.command(
        name="balance", description="Check your balance or someone else's."
    )
    @app_commands.describe(user="Whose balance to check; leave empty for yours")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def balance(
        self, interaction: discord.Interaction, user: discord.User = None
    ):
        user = user or interaction.user
        await self._open_bank(interaction, user, await self.economy.profile(user.id))

    @app_commands.command(name="give", description="Give another player money.")
    @app_commands.describe(
        user="Who gets the money",
        amount="How much to give: 5000, 5k, 50% or all",
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def give(
        self,
        interaction: discord.Interaction,
        user: discord.User,
        amount: app_commands.Range[str, 1, 20],
    ):
        if await self._in_blackjack(interaction):
            return
        if user.id == interaction.user.id:
            await refuse(interaction, "You can't give money to yourself!")
            return
        if user.bot:
            await refuse(interaction, "You can't give money to bots!")
            return

        wallet = await self.economy.wallet(interaction.user.id)
        amount = rules.parse_amount(amount, wallet)  # refusals reply privately
        if rules.give_needs_confirm(amount, wallet):
            ask = views.GiveConfirm(self.economy, interaction.user, user, amount)
            await interaction.response.send_message(
                embed=views.give_ask_embed(interaction.user, user, amount, wallet),
                view=ask,
            )
            ask.message = await interaction.original_response()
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
        await self._claim(interaction)

    async def _claim(self, interaction: discord.Interaction) -> bool:
        """/daily, also from a streak reminder's button: True when claimed."""
        user_id = interaction.user.id
        lottery = getattr(self.bot, "lottery", None)
        try:
            claim = await self.economy.claim_daily(user_id)
        except AlreadyClaimed as e:
            # Not a bare error: show where they stand, privately.
            profile = await self.economy.profile(user_id)
            embed = views.already_claimed_embed(interaction.user, e.next_reset, profile)
            embeds.add_lines(embed, rules.tip(f"{rules.EARN_MORE} until then"))
            if lottery is not None:
                new = await lottery.catch_up_daily_ticket(user_id)
                _lottery_section(embed, await lottery.status(user_id), new)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return False
        logger.info(f"[DAILY] {user_id}: {claim.total}, streak {claim.streak}")
        embed = views.daily_embed(interaction.user, claim)
        embeds.add_lines(embed, rules.tip(rules.EARN_MORE))
        if lottery is not None:
            _lottery_section(embed, await lottery.daily_ticket(user_id), new=True)
        await interaction.response.send_message(embed=embed)
        return True

    async def _claim_from_reminder(self, interaction: discord.Interaction) -> None:
        """The reminder's Claim daily button: /daily, then the button goes."""
        if await self._claim(interaction) and interaction.message is not None:
            try:
                await interaction.message.edit(
                    view=views.StreakReminder(self._claim_from_reminder, claimed=True),
                    allowed_mentions=NO_PINGS,
                )
            except discord.HTTPException as e:  # the claim itself went through
                logger.warning(f"Couldn't close a streak reminder: {e}")

    @tasks.loop(hours=1)
    @keep_running
    async def streak_reminders(self):
        """DMs players whose daily streak is about to break."""
        for user_id, streak in await self.economy.due_reminders():
            try:
                user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
                await user.send(
                    view=views.StreakReminder(self._claim_from_reminder, streak)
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
    @keep_running
    async def heartbeat(self):
        """Notes that the bot is up, so time it's offline doesn't count against streaks or draws."""
        await self.economy.uptime.beat()

    # ---------------- Bank ----------------

    @app_commands.command(name="bank", description="Deposit and withdraw money.")
    @app_commands.describe(user="Whose bank to look at; leave empty for yours")
    async def bank(
        self, interaction: discord.Interaction, user: discord.User | None = None
    ):
        await self._open_bank(interaction, user or interaction.user)

    async def _open_bank(
        self,
        interaction: discord.Interaction,
        user: discord.abc.User,
        profile: Profile | None = None,
    ) -> None:
        """The bank card: Deposit and Withdraw under your own; someone else's
        only to look at. /balance passes their profile for the extra lines."""
        wallet = await self.economy.wallet(user.id)
        bank = await self.economy.bank(user.id)
        if user.id != interaction.user.id:
            await interaction.response.send_message(
                view=Still(views.bank_card(user, wallet, bank, profile=profile))
            )
            return
        panel = views.BankPanel(
            self.economy,
            user,
            wallet,
            bank,
            busy=lambda user_id: user_id in self.bot.active_blackjack_players,
            profile=profile,
            daily_ready=await hints.daily_ready(
                self.economy.repo, user.id, self.economy.clock()
            ),
        )
        await panel.open(interaction)

    @tasks.loop(time=time(0, 0, tzinfo=UTC))
    @keep_running
    async def daily_interest(self):
        """Pays bank interest and saves the day's economy snapshot."""
        await self.close_the_day()

    async def close_the_day(self) -> None:
        night = await self.economy.close_the_day()
        if night is None:
            return  # done already today
        paid, snap = night
        logger.info(
            f"💸 Daily interest: {paid.total:,} to {paid.accounts} accounts. "
            f"Economy: {snap.players} players, {snap.wallets:,} in wallets, "
            f"{snap.banks:,} in banks, {snap.active} active today."
        )
        if paid.accounts:  # nothing to announce on a night no bank earned
            await self.bot.channels.broadcast(
                self.bot, "interest_channel_id", views.interest_card(paid)
            )

    @daily_interest.before_loop
    async def _before_interest(self):
        await self.bot.wait_until_ready()
        await self.close_the_day()  # catch up on a midnight missed while offline


async def setup(bot) -> None:
    await bot.add_cog(Economy(bot))
