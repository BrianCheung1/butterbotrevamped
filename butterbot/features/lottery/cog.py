"""/lottery: a public panel showing the jackpot and who's playing, private
panels to buy tickets, and the draw at midnight UTC."""

import datetime
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.core.notice import Notice
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.core.views import OwnedView
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import explain
from butterbot.features.economy.rules import IN_BLACKJACK
from butterbot.features.lottery import rules
from butterbot.features.lottery.service import LotteryService, LotteryStatus
from butterbot.features.lottery.views import (
    FREE,
    TICKET,
    draw_embed,
    lottery_embed,
    public_embed,
)

logger = setup_logger("Lottery")

ANNOUNCE_IN = "leaderboard_announcements_channel_id"
IDLE_FOR = datetime.timedelta(minutes=15)  # a public panel stops updating after

Changed = Callable[[], Awaitable[None]]


async def nothing_changed() -> None:
    pass


async def buy_notice(
    service: LotteryService, user_id: int, count: int, busy: bool
) -> Notice:
    """Buy tickets; what to tell the player."""
    if busy:
        return Notice.failure(IN_BLACKJACK)
    if count < 1:
        return Notice.failure(
            f"Type a number of tickets from 1 to {rules.MAX_TICKETS}."
        )
    try:
        bought, _ = await service.buy(user_id, count)
    except EconomyError as e:
        return Notice.failure(await explain(service.repo.economy, user_id, e))
    logger.info(f"[LOTTERY] {user_id} bought {count}, now {bought}")
    return Notice.success(f"You've bought **{bought}** ticket(s) for tonight's draw.")


async def free_notice(service: LotteryService, user_id: int, count: int) -> Notice:
    """Use saved free tickets; what to tell the player."""
    try:
        used = await service.use_free(user_id, count)
    except EconomyError as e:
        return Notice.failure(str(e))
    logger.info(f"[LOTTERY] {user_id} used {used} free ticket(s)")
    return Notice.success(f"You've put **{used}** free ticket(s) into tonight's draw.")


class TicketModal(discord.ui.Modal, title="Buy lottery tickets"):
    count = discord.ui.TextInput(
        label="How many tickets?",
        placeholder=f"1 to {rules.MAX_TICKETS}",
        max_length=3,
    )

    def __init__(self, on_count) -> None:
        super().__init__()
        self.on_count = on_count

    async def on_submit(self, interaction: discord.Interaction) -> None:
        text = self.count.value.strip()
        await self.on_count(interaction, int(text) if text.isdigit() else 0)


class LotteryPanel(OwnedView):
    """One player's private panel: their tickets, chance and saved tickets."""

    def __init__(
        self,
        service: LotteryService,
        user: discord.abc.User,
        status: LotteryStatus,
        busy=lambda user_id: False,
        on_change: Changed = nothing_changed,
    ) -> None:
        super().__init__(
            user.id, hint="Run `/lottery` to buy your own tickets.", timeout=300
        )
        self.service, self.user, self.status, self.busy = service, user, status, busy
        self.on_change = on_change
        self._sync()

    def _sync(self) -> None:
        left = rules.MAX_TICKETS - self.status.mine.paid
        afford = self.status.wallet // rules.TICKET_PRICE
        self.buy_one.disabled = left < 1 or afford < 1
        self.buy_ten.disabled = left < 10 or afford < 10
        self.buy_some.disabled = left < 1 or afford < 1
        free_left = rules.can_use_free(
            self.status.saved, self.status.mine.free, rules.MAX_FREE_PER_DRAW
        )
        self.use_one.disabled = free_left < 1
        self.use_all.disabled = free_left < 2
        self.use_all.label = (
            f"Use {free_left} free" if free_left > 1 else "Use all free"
        )

    def embed(self, notice: Notice | None = None) -> discord.Embed:
        return lottery_embed(self.user, self.status, notice)

    async def _show(self, interaction: discord.Interaction, notice: Notice) -> None:
        self.status = await self.service.status(self.user.id)
        self._sync()
        await interaction.response.edit_message(embed=self.embed(notice), view=self)
        if notice.succeeded:
            await self.on_change()

    async def buy(self, interaction: discord.Interaction, count: int) -> None:
        busy = self.busy(self.user.id)
        await self._show(
            interaction, await buy_notice(self.service, self.user.id, count, busy)
        )

    async def use_free(self, interaction: discord.Interaction, count: int) -> None:
        await self._show(
            interaction, await free_notice(self.service, self.user.id, count)
        )

    @discord.ui.button(label="Buy 1", emoji=TICKET, style=discord.ButtonStyle.primary)
    async def buy_one(self, interaction: discord.Interaction, button) -> None:
        await self.buy(interaction, 1)

    @discord.ui.button(label="Buy 10", emoji=TICKET, style=discord.ButtonStyle.primary)
    async def buy_ten(self, interaction: discord.Interaction, button) -> None:
        await self.buy(interaction, 10)

    @discord.ui.button(label="Buy…", style=discord.ButtonStyle.secondary)
    async def buy_some(self, interaction: discord.Interaction, button) -> None:
        await interaction.response.send_modal(TicketModal(self.buy))

    @discord.ui.button(
        label="Use 1 free", emoji=FREE, style=discord.ButtonStyle.success, row=1
    )
    async def use_one(self, interaction: discord.Interaction, button) -> None:
        await self.use_free(interaction, 1)

    @discord.ui.button(
        label="Use all free", emoji=FREE, style=discord.ButtonStyle.success, row=1
    )
    async def use_all(self, interaction: discord.Interaction, button) -> None:
        await self.use_free(interaction, rules.MAX_FREE_PER_DRAW)


class PublicPanel(discord.ui.View):
    """The panel everyone sees. Its buttons work for anyone, and answer only
    the person who pressed them. Persistent, so it still works after a restart."""

    def __init__(self, cog: "Lottery") -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(
        label="Buy 1",
        emoji=TICKET,
        style=discord.ButtonStyle.primary,
        custom_id="lottery:buy1",
    )
    async def buy_one(self, interaction: discord.Interaction, button) -> None:
        await self.cog.act(interaction, buy=1)

    @discord.ui.button(
        label="Buy 10",
        emoji=TICKET,
        style=discord.ButtonStyle.primary,
        custom_id="lottery:buy10",
    )
    async def buy_ten(self, interaction: discord.Interaction, button) -> None:
        await self.cog.act(interaction, buy=10)

    @discord.ui.button(
        label="Buy…", style=discord.ButtonStyle.secondary, custom_id="lottery:buy"
    )
    async def buy_some(self, interaction: discord.Interaction, button) -> None:
        async def bought(modal_interaction, count: int) -> None:
            await self.cog.act(modal_interaction, buy=max(count, 0) or -1)

        await interaction.response.send_modal(TicketModal(bought))

    @discord.ui.button(
        label="Use free tickets",
        emoji=FREE,
        style=discord.ButtonStyle.success,
        custom_id="lottery:free",
    )
    async def use_free(self, interaction: discord.Interaction, button) -> None:
        await self.cog.act(interaction, free=rules.MAX_FREE_PER_DRAW)

    @discord.ui.button(
        label="My tickets",
        emoji="🎯",
        style=discord.ButtonStyle.secondary,
        custom_id="lottery:mine",
    )
    async def mine(self, interaction: discord.Interaction, button) -> None:
        await self.cog.act(interaction)


@dataclass
class Live:
    """A public panel that's still being updated."""

    message: discord.Message | discord.PartialMessage


class Lottery(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: LotteryService = bot.lottery
        self.live: dict[int, Live] = {}  # channel id -> its public panel
        self.last_change = utcnow()

    async def cog_load(self) -> None:
        self.bot.add_view(PublicPanel(self))  # old panels' buttons keep working
        start_jobs(self.bot, self.midnight_draw, self.close_idle_panels)

    async def cog_unload(self) -> None:
        self.midnight_draw.cancel()
        self.close_idle_panels.cancel()

    def _busy(self, user_id: int) -> bool:
        return user_id in self.bot.active_blackjack_players

    async def _public_embed(self, closed: bool = False) -> discord.Embed:
        status = await self.service.status(0)
        return public_embed(
            status,
            await self.service.activity(),
            closed,
            await self.service.jackpot_winners(),
        )

    @app_commands.command(
        name="lottery", description="See tonight's jackpot and buy tickets."
    )
    async def lottery(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=await self._public_embed(), view=PublicPanel(self)
        )
        sent = await interaction.original_response()
        channel_id = interaction.channel_id or 0
        old = self.live.pop(channel_id, None)
        if old is not None:  # one live panel per channel: replace the old one
            try:
                await old.message.delete()
            except discord.HTTPException:
                pass
        # Edit through the channel when we can: the interaction's own token
        # stops working after 15 minutes.
        channel = interaction.channel
        message = (
            channel.get_partial_message(sent.id)
            if hasattr(channel, "get_partial_message")
            else sent
        )
        self.live[channel_id] = Live(message)
        self.last_change = utcnow()

    async def act(
        self, interaction: discord.Interaction, buy: int = 0, free: int = 0
    ) -> None:
        """A public panel button: do it, then answer with a private panel."""
        user = interaction.user
        notice = None
        if await self.service.catch_up_daily_ticket(user.id):
            notice = Notice.info(
                f"{FREE} You claimed `/daily` today, so a free ticket was saved for you."
            )
        if buy:
            notice = await buy_notice(self.service, user.id, buy, self._busy(user.id))
        elif free:
            notice = await free_notice(self.service, user.id, free)
        panel = LotteryPanel(
            self.service,
            user,
            await self.service.status(user.id),
            busy=self._busy,
            on_change=self.refresh,
        )
        await interaction.response.send_message(
            embed=panel.embed(notice), view=panel, ephemeral=True
        )
        if notice and notice.succeeded:
            await self.refresh()

    async def refresh(self) -> None:
        """Show the latest numbers on every live public panel."""
        self.last_change = utcnow()
        if not self.live:
            return
        embed = await self._public_embed()
        for channel_id, live in list(self.live.items()):
            try:
                await live.message.edit(embed=embed)
            except discord.HTTPException as e:
                logger.warning(f"Lottery panel in {channel_id} can't update: {e}")
                self.live.pop(channel_id, None)

    async def close_all(self) -> None:
        """Stop updating the public panels: freeze their numbers and take the
        buttons off."""
        if not self.live:
            return
        embed = await self._public_embed(closed=True)
        for live in self.live.values():
            try:
                await live.message.edit(embed=embed, view=None)
            except discord.HTTPException:
                pass
        self.live.clear()

    @tasks.loop(minutes=1)
    @keep_running
    async def close_idle_panels(self) -> None:
        """Stops updating public lottery panels after 15 minutes with no changes."""
        if self.live and utcnow() - self.last_change >= IDLE_FOR:
            await self.close_all()

    async def hold_draws(self) -> None:
        for result in await self.service.draw_due():
            draw = result.draw
            logger.info(
                f"[LOTTERY] {draw.draw_date}: jackpot {draw.jackpot}, "
                f"winners {draw.winners} ({draw.tickets} tickets)"
            )
            embed = draw_embed(result)
            await self.bot.channels.broadcast(self.bot, ANNOUNCE_IN, embed)
            for user_id, _ in draw.winners:
                await self._tell_winner(user_id, embed)
            await self.refresh()  # a new day: fresh numbers on the panels
        await self.service.prune_activity()

    async def _tell_winner(self, user_id: int, embed: discord.Embed) -> None:
        try:
            user = await self.bot.fetch_user(user_id)
            await user.send(embed=embed)
        except discord.HTTPException as e:
            logger.warning(f"Couldn't DM the lottery winner {user_id}: {e}")

    # Runs just after midnight so the day's tickets are all in, and on start
    # (the loop's first run) to hold draws missed while the bot was offline.
    @tasks.loop(time=datetime.time(0, 0, 5, tzinfo=datetime.UTC))
    @keep_running
    async def midnight_draw(self) -> None:
        """Draws the daily jackpot at midnight."""
        await self.hold_draws()

    @midnight_draw.before_loop
    async def _ready(self) -> None:
        await self.bot.wait_until_ready()
        await self.hold_draws()  # catch up on missed draws


async def setup(bot) -> None:
    await bot.add_cog(Lottery(bot))
