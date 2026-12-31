"""/lottery: a public panel showing the jackpot and who's playing, private
panels to buy tickets (views.py), and the draw at midnight UTC. Public panels
stay live for good: the bot keeps where they are over restarts
(database/cache/lottery_panels.json) and redraws them on every change."""

import asyncio
import datetime
from dataclasses import dataclass

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import background, cache
from butterbot.core.logger import setup_logger
from butterbot.core.replies import NO_PINGS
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
LIVE_LIMIT = 50  # live public panels at once; past it the oldest freezes
KEPT = "lottery_panels"  # where they are, kept over restarts


@dataclass
class Live:
    """A public panel that's still being updated."""

    message: discord.Message | discord.PartialMessage


class Lottery(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: LotteryService = bot.lottery
        # channel id -> its public panel, the least recently posted first
        self.live: dict[int, Live] = {}
        self._redrawing = False  # a refresh() is editing the panels
        self._stale = False  # something changed since its numbers were read
        self._tasks: set[asyncio.Task] = set()

    async def cog_load(self) -> None:
        self.bot.add_view(self._buttons())  # old panels' buttons keep working
        await self.service.raise_to_start()
        start_jobs(self.bot, self.midnight_draw)

    async def cog_unload(self) -> None:
        self.midnight_draw.cancel()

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
        await self._track(channel_id, message)

    async def _track(self, channel_id: int, message) -> None:
        """Keep `message` live as the channel's panel (the newest), freezing
        the oldest past LIVE_LIMIT, and remember them for the next start."""
        self.live.pop(channel_id, None)
        self.live[channel_id] = Live(message)
        while len(self.live) > LIVE_LIMIT:
            oldest = self.live.pop(next(iter(self.live)))
            await self._freeze(oldest)
        await self._save()

    async def _freeze(self, live: Live) -> None:
        """Stop updating a panel: freeze its numbers and take its buttons off."""
        panel = self._public_panel(await self._public_data(), closed=True)
        try:
            await live.message.edit(view=panel, embed=None, allowed_mentions=NO_PINGS)
        except discord.HTTPException:
            pass

    async def _save(self) -> None:
        await cache.keep(
            KEPT, {str(channel): live.message.id for channel, live in self.live.items()}
        )

    async def restore(self) -> None:
        """At startup: the panels that were live before the restart, so the
        next change (or the catch-up below) redraws them without a click."""
        for channel_id, message_id in ((await cache.kept(KEPT)) or {}).items():
            channel = self.bot.get_partial_messageable(int(channel_id))
            self.live[int(channel_id)] = Live(channel.get_partial_message(message_id))

    async def refresh(self) -> None:
        """Show the latest numbers on every live public panel.

        One redraw at a time: changes during it make it go round once more
        with fresh numbers, so a slow redraw never puts older numbers over
        newer ones, and a burst of buys edits each panel a few times, not
        once per buy."""
        self._stale = True
        if self._redrawing:
            return
        self._redrawing = True
        gone = False  # a panel was deleted: forget it for the next start too
        try:
            while self._stale and self.live:
                self._stale = False
                data = await self._public_data()
                for channel_id, live in list(self.live.items()):
                    # embed=None: a post from before V2 becomes the V2 panel.
                    try:
                        await live.message.edit(
                            view=self._public_panel(data),
                            embed=None,
                            allowed_mentions=NO_PINGS,
                        )
                    except (discord.NotFound, discord.Forbidden) as e:
                        # deleted, or the bot can't see the channel any more
                        logger.warning(f"Lottery panel in {channel_id} is gone: {e}")
                        self.live.pop(channel_id, None)
                        gone = True
                    except discord.HTTPException as e:
                        # a Discord hiccup: keep it, the next change redraws it
                        logger.warning(
                            f"Lottery panel in {channel_id} can't update: {e}"
                        )
        finally:
            self._redrawing = False
        if gone:
            await self._save()

    def adopt(self, pressed: discord.Interaction) -> None:
        """A click on a public panel this bot isn't updating (frozen past the
        limit, or posted before the panels were kept): update it again. A
        channel's newer panel keeps its place."""
        channel_id = pressed.channel_id or 0
        if pressed.message is not None and channel_id not in self.live:

            async def take_back() -> None:
                await self._track(channel_id, pressed.message)
                # Its numbers may be old (maybe from before a draw): redraw
                # it now, without holding up the click's answer.
                await self.refresh()

            task = background.run(take_back(), "Lottery panel take back")
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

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
        await self.restore()
        await self.hold_draws()  # catch up on missed draws
        await self.refresh()  # numbers from before the restart: show today's


async def setup(bot) -> None:
    await bot.add_cog(Lottery(bot))
