"""/lottery: a public panel showing the jackpot and who's playing, private
panels to buy tickets (views.py), and the draw at midnight UTC."""

import datetime
from dataclasses import dataclass

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.core.notice import Notice
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.features.lottery.service import LotteryService
from butterbot.features.lottery.views import (
    FREE,
    LotteryPanel,
    PublicPanel,
    buy_notice,
    draw_embed,
    free_notice,
    public_embed,
)

logger = setup_logger("Lottery")

ANNOUNCE_IN = "leaderboard_announcements_channel_id"
IDLE_FOR = datetime.timedelta(minutes=15)  # a public panel stops updating after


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
        self.bot.add_view(PublicPanel(self.act))  # old panels' buttons keep working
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
            embed=await self._public_embed(), view=PublicPanel(self.act)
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
