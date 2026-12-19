"""/lottery: a public panel showing the jackpot and who's playing, private
panels to buy tickets (views.py), and the draw at midnight UTC."""

import asyncio
import datetime
from dataclasses import dataclass

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.features.channels import rules as channel_rules
from butterbot.features.lottery.service import LotteryService
from butterbot.features.lottery.views import (
    PublicPanel,
    draw_card,
    public_card,
)

logger = setup_logger("Lottery")

ANNOUNCE_IN = channel_rules.LEADERBOARDS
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
        self._redrawing = False  # a refresh() is editing the panels
        self._stale = False  # something changed since its numbers were read
        self._tasks: set[asyncio.Task] = set()

    async def cog_load(self) -> None:
        self.bot.add_view(self._buttons())  # old panels' buttons keep working
        start_jobs(self.bot, self.midnight_draw, self.close_idle_panels)

    async def cog_unload(self) -> None:
        self.midnight_draw.cancel()
        self.close_idle_panels.cancel()

    def _busy(self, user_id: int) -> bool:
        return user_id in self.bot.active_blackjack_players

    def _buttons(self) -> PublicPanel:
        """The public panel's buttons only, to register for old posts."""
        return PublicPanel(self.service, self._busy, self.refresh, self.adopt)

    async def _public_data(self) -> tuple:
        """What the public panels show: status, activity and past winners."""
        return (
            await self.service.status(0),
            await self.service.activity(),
            await self.service.jackpot_winners(),
        )

    def _public_panel(self, data: tuple, closed: bool = False) -> PublicPanel:
        """The public panel showing `data` (no buttons once closed). A live
        one is one per post: discord.py files each panel with buttons under
        its message. A closed one has none, so one can serve every post."""
        status, activity, winners = data
        card = public_card(status, activity, closed, winners)
        return PublicPanel(
            self.service, self._busy, self.refresh, self.adopt, card, closed
        )

    @app_commands.command(
        name="lottery", description="See tonight's jackpot and buy tickets."
    )
    async def lottery(self, interaction: discord.Interaction) -> None:
        panel = self._public_panel(await self._public_data())
        await interaction.response.send_message(view=panel)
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

    async def refresh(self) -> None:
        """Show the latest numbers on every live public panel.

        One redraw at a time: changes during it make it go round once more
        with fresh numbers, so a slow redraw never puts older numbers over
        newer ones, and a burst of buys edits each panel a few times, not
        once per buy."""
        self.last_change = utcnow()
        self._stale = True
        if self._redrawing:
            return
        self._redrawing = True
        try:
            while self._stale and self.live:
                self._stale = False
                data = await self._public_data()
                for channel_id, live in list(self.live.items()):
                    # embed=None: a post from before V2 becomes the V2 panel.
                    try:
                        await live.message.edit(
                            view=self._public_panel(data), embed=None
                        )
                    except discord.HTTPException as e:
                        logger.warning(
                            f"Lottery panel in {channel_id} can't update: {e}"
                        )
                        self.live.pop(channel_id, None)
        finally:
            self._redrawing = False

    def adopt(self, pressed: discord.Interaction) -> None:
        """A click on a public panel this bot isn't updating (it was posted
        before a restart, which forgets `live`): update it again, and close it
        after 15 quiet minutes like the rest, counted from this click. A
        channel's newer panel keeps its place."""
        channel_id = pressed.channel_id or 0
        if pressed.message is not None and channel_id not in self.live:
            self.live[channel_id] = Live(pressed.message)
            # Its numbers are from before the restart (maybe before a draw):
            # redraw it now, without holding up the click's answer.
            task = asyncio.create_task(self.refresh())
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def close_all(self) -> None:
        """Stop updating the public panels: freeze their numbers and take the
        buttons off."""
        if not self.live:
            return
        panel = self._public_panel(await self._public_data(), closed=True)
        for live in self.live.values():  # no buttons: one panel serves them all
            try:
                await live.message.edit(view=panel, embed=None)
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
            card = draw_card(result)
            await self.bot.channels.broadcast(
                self.bot, ANNOUNCE_IN, card, event=channel_rules.LOTTERY_DRAW
            )
            for user_id, _ in draw.winners:
                await self._tell_winner(user_id, card)
            await self.refresh()  # a new day: fresh numbers on the panels
        await self.service.prune_activity()

    async def _tell_winner(self, user_id: int, card: discord.ui.LayoutView) -> None:
        try:
            user = await self.bot.fetch_user(user_id)
            await user.send(view=card)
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
