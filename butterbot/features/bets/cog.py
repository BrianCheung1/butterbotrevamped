"""/bet start: anyone opens a pool bet from a form (question, choices, minutes);
anyone bets from the card; whoever opened it (or a mod) posts the result."""

import asyncio
from dataclasses import dataclass
from time import monotonic

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import activity, background, embeds, lookup
from butterbot.core.checks import is_owner_check, is_owner_or_mod_check
from butterbot.core.logger import setup_logger
from butterbot.core.notice import Notice
from butterbot.core.replies import NO_PINGS, refuse
from butterbot.core.scheduling import is_live, keep_running, start_jobs
from butterbot.core.views import PRIVATE
from butterbot.features.bets import rules, views
from butterbot.features.bets.repository import Bet, BetClosed, OtherSide
from butterbot.features.bets.rules import Status
from butterbot.features.bets.service import BetService, Closed
from butterbot.features.economy import hints
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import EconomyRefusals
from butterbot.features.economy.rules import IN_BLACKJACK
from butterbot.features.economy.views import AmountModal

logger = setup_logger("Bets")

SERVER_ONLY = (
    "Bets run in a server the bot is in, so it can post the result. "
    "Add it with `/invite`."
)
TOOLS_FOR = "Only whoever opened this bet, or a mod, can manage it or pick its result."
EMPTY_WALLET = "Your wallet is empty, so there's nothing to bet."
STILL_OPEN = (
    "Betting is still open. End it first with Manage bet, then pick the result."
)
YOUR_STAKE = (
    "You have money on this bet, so a mod with no money on it has to manage it "
    "and pick its result."
)


def _can_see(interaction: discord.Interaction, bet: Bet) -> bool:
    """Whether the viewer can see the bet's channel (a mods-only bet stays
    hidden from /bet list)."""
    channel = interaction.guild.get_channel_or_thread(bet.channel_id or 0)
    return (
        channel is not None and channel.permissions_for(interaction.user).view_channel
    )


@dataclass
class Sticky:
    """A bet's card, kept near the bottom of its chat until the bet ends
    (in memory: after a restart it starts counting again)."""

    channel_id: int
    seen: int = 0  # messages under the card since it was sent
    moved: float = 0.0  # monotonic time it was last sent again
    moving: bool = False  # a send is waiting for STICKY_GAP


class Bets(EconomyRefusals, commands.Cog):
    group = app_commands.Group(
        name="bet", description="Pool bets on any question", guild_only=True
    )

    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: BetService = bot.bets
        self._locks: dict[int, asyncio.Lock] = {}  # one card edit at a time
        self._timers: dict[int, asyncio.Task] = {}  # each bet's close, on time
        self._sticky: dict[int, Sticky] = {}  # bets not ended yet, by id

    async def cog_load(self) -> None:
        views.BetButton.handler = self.pressed
        self.bot.add_dynamic_items(views.BetButton)
        start_jobs(self.bot, self.settle_bets)
        for bet in await self.service.repo.waiting():
            if bet.message_id is not None:
                self._sticky[bet.id] = Sticky(bet.channel_id)
            if is_live(self.bot):  # a test bot never logs in to see them close
                self._close_on_time(bet)

    async def cog_unload(self) -> None:
        views.BetButton.handler = None
        self.settle_bets.cancel()
        for timer in self._timers.values():
            timer.cancel()
        self._timers.clear()
        self._sticky.clear()

    # ---------------- Opening ----------------

    @group.command(
        name="start", description="Open a pool bet: your question and its choices."
    )
    async def start(self, interaction: discord.Interaction) -> None:
        # The card is edited for hours: the bot itself must be in the server
        # (not only installed by someone).
        if not interaction.is_guild_integration() or interaction.channel is None:
            await refuse(interaction, SERVER_ONLY)
            return
        await self.service.check_can_open(interaction.guild.id, interaction.user.id)
        await interaction.response.send_modal(views.BetForm(self._open))

    @group.command(name="list", description="See the bets going on in this server.")
    async def list_bets(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await refuse(interaction, SERVER_ONLY)
            return
        found = [
            (bet, await self.service.repo.stakes(bet.id))
            for bet in await self.service.repo.open_in(interaction.guild.id)
            if _can_see(interaction, bet)
        ]
        await interaction.response.send_message(
            view=views.ongoing(
                interaction.guild.id, found, self.service.clock(), interaction.user.id
            ),
            ephemeral=True,
        )

    async def _open(
        self, interaction: discord.Interaction, question: str, text: str, minutes: str
    ) -> None:
        if not question:
            await refuse(interaction, "Write the question the bet is about.")
            return
        try:
            answers = rules.parse_answers(text)
            window = rules.parse_minutes(minutes)
        except rules.BadForm as e:
            await refuse(interaction, str(e))
            return
        try:
            bet = await self.service.open(
                interaction.guild.id, interaction.channel.id, interaction.user.id,
                question, answers, window,
            )  # fmt: skip
        except EconomyError as e:  # the limits, reached while the form was open
            await refuse(interaction, e.message)
            return
        await self._post(interaction, bet)

    async def _post(self, interaction: discord.Interaction, bet: Bet) -> None:
        """The new bet's card, as the reply (the command's or the form's)."""
        view = views.post(bet, [], self.service.clock())
        try:
            if interaction.response.is_done():
                message = await interaction.followup.send(view=view, wait=True)
            else:
                await interaction.response.send_message(view=view)
                message = None
        except discord.HTTPException:
            await self.service.cancel(bet.id, "the bot")  # no card: no bet
            raise
        if message is None:  # posted: only its id is missing
            try:
                message = await interaction.original_response()
            except discord.HTTPException as e:  # it still takes stakes from clicks
                logger.warning(f"[BET] #{bet.id}: couldn't read its card's id: {e}")
                return
        await self.service.repo.set_message(bet.id, interaction.channel.id, message.id)
        self._sticky[bet.id] = Sticky(interaction.channel.id, moved=monotonic())
        logger.info(f"[BET] #{bet.id} opened by {interaction.user.id}: {bet.sides}")
        if is_live(self.bot):
            self._close_on_time(bet)

    # ---------------- The card's buttons ----------------

    async def pressed(
        self, interaction: discord.Interaction, bet_id: int, action: str
    ) -> None:
        bet = await self.service.repo.get(bet_id)
        if bet is None:
            await refuse(interaction, "This bet is gone.")
            return
        if action == views.MANAGE:
            await self._manage(interaction, bet)
            return
        if action == views.RESULT:
            await self._pick_result(interaction, bet)
            return
        if action.startswith(f"{views.RESULT}_"):  # a card drawn with answers
            await self._pick_result(interaction, bet, action.split("_", 1)[1])
            return
        side = action.removeprefix(f"{views.STAKE}_")
        if side not in bet.sides:
            await refuse(interaction, "That button doesn't do anything any more.")
            return
        if not bet.taking(self.service.clock()):
            await refuse(interaction, BetClosed().message)
            await self._betting_closed(bet)  # if its timer hasn't yet
            return
        mine = await self.service.repo.stake_of(bet_id, interaction.user.id)
        if mine and mine[0] != side:  # before the form, not after it
            await refuse(interaction, OtherSide(views.answer(bet, mine[0])).message)
            return
        have = mine[1] if mine else 0
        wallet = await self.bot.economy.repo.wallet(interaction.user.id)
        if wallet <= 0:  # nothing to bet: say how to get some, before the form
            hint = await hints.money_hint_for(
                self.bot.economy.repo, interaction.user.id
            )
            await refuse(interaction, f"{EMPTY_WALLET}\n{hint}")
            return

        async def stake(submitted: discord.Interaction, text: str) -> None:
            await self._stake(submitted, bet_id, side, text)

        await interaction.response.send_modal(
            AmountModal(
                views.stake_title(bet, side, have),
                views.stake_description(bet, side, wallet, have),
                stake,
            )
        )

    async def _stake(
        self, interaction: discord.Interaction, bet_id: int, side: str, text: str
    ) -> None:
        user_id = interaction.user.id
        if user_id in self.bot.active_blackjack_players:
            await refuse(interaction, IN_BLACKJACK)
            return
        try:
            wallet = await self.service.place(bet_id, user_id, side, text)
        except EconomyError as e:
            await refuse(
                interaction, await hints.explain(self.bot.economy.repo, user_id, e)
            )
            return
        async with self._lock(bet_id):  # card edits land in order, fresh
            bet = await self.service.repo.get(bet_id)
            stakes = await self.service.repo.stakes(bet_id)
            moved = (  # the form came from a card since sent again
                bet.message_id is not None
                and interaction.message is not None
                and interaction.message.id != bet.message_id
            )
            if bet.status != Status.OPEN:  # settled meanwhile: its card is drawn
                await interaction.response.defer()
            elif moved:
                await interaction.response.defer()
                await self._draw(bet)
            else:
                try:
                    await interaction.response.edit_message(
                        view=views.post(bet, stakes, self.service.clock()),
                        allowed_mentions=NO_PINGS,
                    )
                except discord.HTTPException as e:  # the stake itself went through
                    logger.warning(f"Couldn't redraw bet #{bet_id} after a stake: {e}")
                    await interaction.response.defer()
        amount = sum(s.amount for s in stakes if s.user_id == user_id)
        logger.info(f"[BET] #{bet_id}: {user_id} on {side}, total {amount}")
        message = await interaction.followup.send(
            embed=embeds.success(
                "Bet placed", description=views.placed_line(bet, side, amount, wallet)
            ),
            ephemeral=True,
            wait=True,
        )
        # One "Bet placed" at a time: the next stake's replaces it.
        await PRIVATE.keep(user_id, "bet-placed", None, message)

    async def _may_run(self, interaction: discord.Interaction, bet: Bet) -> bool:
        """The opener or a mod, with no money on it (no settling your own bet),
        or the bot owner, even with money on it."""
        if is_owner_check(interaction):
            return True
        opener = interaction.user.id == bet.created_by
        if not opener and not is_owner_or_mod_check(interaction):
            await refuse(interaction, TOOLS_FOR)
            return False
        if await self._has_stake(bet.id, interaction.user.id):
            await refuse(interaction, YOUR_STAKE)
            return False
        return True

    def _checked(self, bet_id: int, run):
        """A panel button that checks again: they may have bet since it opened."""

        async def checked(click: discord.Interaction, *args) -> None:
            if not is_owner_check(click) and await self._has_stake(
                bet_id, click.user.id
            ):
                await refuse(click, YOUR_STAKE)
                return
            await run(click, *args)

        return checked

    async def _manage(self, interaction: discord.Interaction, bet: Bet) -> None:
        if not await self._may_run(interaction, bet):
            return
        name = interaction.user.display_name

        async def close_betting(click: discord.Interaction) -> None:
            closed = await self.service.close_betting(bet.id)
            panel.bet = closed or await self.service.repo.get(bet.id) or panel.bet
            panel.notice = Notice.info(
                f"🔒 Betting ended. Press **{views.RESULT_EMOJI} {views.RESULT_LABEL}** "
                "on the card "
                "once you know the answer."
                if closed
                else "Betting had already ended."
            )
            await panel.show(click)  # answer first: the card edit can be slow
            if closed is not None:
                await self._betting_closed(closed)

        async def cancel(click: discord.Interaction) -> None:
            closed = await self.service.cancel(bet.id, name)
            await self._after(click, panel, closed, "This bet is already over.")

        async def add_time(click: discord.Interaction) -> None:
            now = await self.service.repo.get(bet.id) or panel.bet
            if not now.taking(self.service.clock()) or now.reposted:
                await refuse(click, "Betting has already ended.")
                return
            left = views.time_left(now, self.service.clock())
            await click.response.send_modal(
                views.AddTimeForm(left, self._checked(bet.id, added))
            )

        async def added(submitted: discord.Interaction, text: str) -> None:
            # Under the bet's lock: the close timer and End betting now can't
            # run halfway through, and the timer is replaced in the same step.
            async with self._lock(bet.id):
                try:
                    extended = await self.service.extend(bet.id, text)
                except rules.BadForm as e:
                    await refuse(submitted, str(e))
                    return
                if extended is not None:
                    self._retime(extended)
            panel.bet = extended or await self.service.repo.get(bet.id) or panel.bet
            panel.notice = Notice.info(
                f"⏱️ Betting now closes {embeds.relative(extended.closes_at)}."
                if extended
                else "Betting had already ended."
            )
            await panel.show(submitted)
            if extended is not None:
                logger.info(
                    f"[BET] #{bet.id}: betting extended to {extended.closes_at}"
                )
                await self._redraw(extended)

        panel = views.ManageBet(
            interaction.user.id, bet,
            self._checked(bet.id, close_betting), self._checked(bet.id, cancel),
            lambda: panel.bet.taking(self.service.clock()),
            self._checked(bet.id, add_time),
        )  # fmt: skip
        await panel.open(interaction, ephemeral=True)

    async def _pick_result(
        self, interaction: discord.Interaction, bet: Bet, side: str | None = None
    ) -> None:
        if side is not None and side not in bet.sides:
            await refuse(interaction, "That button doesn't do anything any more.")
            return
        if not await self._may_run(interaction, bet):
            return
        if bet.taking(self.service.clock()):  # a card from before betting ended
            await refuse(interaction, STILL_OPEN)
            return
        name = interaction.user.display_name

        async def confirm(click: discord.Interaction, winner: str) -> None:
            closed = await self.service.settle(bet.id, winner, name)
            await self._after(click, panel, closed, "This bet is already over.")

        panel = views.BetResult(
            interaction.user.id, bet, await self.service.repo.stakes(bet.id),
            self._checked(bet.id, confirm), side,
        )  # fmt: skip
        await panel.open(interaction, ephemeral=True)

    async def _has_stake(self, bet_id: int, user_id: int) -> bool:
        return any(s.user_id == user_id for s in await self.service.repo.stakes(bet_id))

    async def _after(self, click, panel, closed: Closed | None, failed: str):
        if closed is None:
            panel.notice = Notice.info(failed)
            panel.bet = await self.service.repo.get(panel.bet.id) or panel.bet
        else:
            panel.notice = views.closed_notice(closed)
            panel.done = True
        await panel.show(click)
        if closed:
            logger.info(
                f"[BET] #{closed.bet.id} closed by {click.user.id}: {closed.bet.status}"
            )
            await self._ended(closed)

    # ---------------- Waiting bets ----------------

    @tasks.loop(minutes=rules.CHECK_EVERY)
    @keep_running
    async def settle_bets(self) -> None:
        """Sends a bet's card again once betting has closed (if its timer
        missed it); gives back bets nobody settled."""
        now = self.service.clock()
        for bet in await self.service.repo.waiting():
            if not bet.taking(now) and not bet.reposted:
                await self._betting_closed(bet)
        for closed in await self.service.give_back_forgotten():
            logger.info(f"[BET] #{closed.bet.id} given back: no result")
            await self._ended(closed)

    @settle_bets.before_loop
    async def _before_settle(self) -> None:
        await self.bot.wait_until_ready()

    async def _redraw(self, bet: Bet, result=None) -> None:
        """Draw the bet's card again where it was posted."""
        if bet.message_id is None:
            return
        async with self._lock(bet.id):
            bet = await self.service.repo.get(bet.id) or bet  # as it is now
            await self._draw(bet, result)
        if bet.status != Status.OPEN:
            self._locks.pop(bet.id, None)  # nothing more to draw

    async def _draw(self, bet: Bet, result=None) -> None:
        """Edit the bet's card where it is now. Hold the bet's lock."""
        try:
            channel = await lookup.find_postable(self.bot, bet.channel_id)
            stakes = await self.service.repo.stakes(bet.id)
            await channel.get_partial_message(bet.message_id).edit(
                view=views.post(bet, stakes, self.service.clock(), result),
                allowed_mentions=NO_PINGS,
            )
        except lookup.LOOKUP_ERRORS as e:
            logger.warning(f"Couldn't redraw bet #{bet.id}'s card: {e}")

    def _retime(self, bet: Bet) -> None:
        """Betting closes at a new time: wait for that one instead."""
        if (timer := self._timers.pop(bet.id, None)) is not None:
            timer.cancel()
        if is_live(self.bot):
            self._close_on_time(bet)

    def _close_on_time(self, bet: Bet) -> None:
        """Send the card again the moment betting closes (the job is the
        fallback, every CHECK_EVERY minutes)."""
        if bet.id in self._timers or bet.reposted:
            return

        async def wait() -> None:
            try:
                await self.bot.wait_until_ready()
                left = (bet.closes_at - self.service.clock()).total_seconds()
                await asyncio.sleep(max(0.0, left))
                fresh = await self.service.repo.get(bet.id)
                if fresh is not None:
                    await self._betting_closed(fresh)
            except asyncio.CancelledError:
                raise
            except Exception:  # the job tries again
                logger.exception(f"Bet #{bet.id}'s close timer failed")
            finally:  # only this timer: Add time may have started a newer one
                if self._timers.get(bet.id) is asyncio.current_task():
                    del self._timers[bet.id]

        self._timers[bet.id] = background.run(wait(), f"Bet #{bet.id} close timer")

    async def _betting_closed(self, bet: Bet) -> None:
        """Betting has closed: send the card again at the bottom of the chat,
        so everyone sees it, and delete the old one. Once per bet; a bet
        settled or still taking stakes is left as it is."""
        async with self._lock(bet.id):
            bet = await self.service.repo.get(bet.id) or bet
            now = self.service.clock()
            if bet.status != Status.OPEN or bet.taking(now) or bet.reposted:
                return
            if await self._send_again(bet):
                logger.info(f"[BET] #{bet.id}: betting closed, card sent again")
                if (sticky := self._sticky.get(bet.id)) is not None:
                    sticky.seen, sticky.moved = 0, monotonic()

    async def _ended(self, closed: Closed) -> None:
        """Settled, cancelled or given back: send the card again at the bottom
        of the chat (no pings), or draw it where it is if that fails."""
        self._sticky.pop(closed.bet.id, None)
        async with self._lock(closed.bet.id):
            bet = await self.service.repo.get(closed.bet.id) or closed.bet
            sent = await self._send_again(bet, closed.result)
        if (timer := self._timers.pop(bet.id, None)) is not None:
            timer.cancel()  # ended before betting closed: nothing to wait for
        if not sent:
            await self._redraw(bet, closed.result)
        self._locks.pop(bet.id, None)  # nothing more to draw

    async def _send_again(self, bet: Bet, result=None, closing: bool = True) -> bool:
        """Post the bet's card as a new message and delete the old one; False
        if it couldn't be sent. Hold the bet's lock. `closing`: betting has
        closed (marks the bet reposted), not just a sticky move."""
        try:
            channel = await lookup.find_postable(self.bot, bet.channel_id)
            stakes = await self.service.repo.stakes(bet.id)
            message = await channel.send(
                view=views.post(bet, stakes, self.service.clock(), result),
                allowed_mentions=NO_PINGS,
            )
        except lookup.LOOKUP_ERRORS as e:
            logger.warning(f"Couldn't send bet #{bet.id}'s card again: {e}")
            return False  # the caller decides: retry later, or edit in place
        old = bet.message_id
        await self.service.repo.set_message(
            bet.id, channel.id, message.id, reposted=closing
        )
        if old is not None:
            try:
                await channel.get_partial_message(old).delete()
            except discord.HTTPException as e:  # deleted already, or no access
                logger.info(f"Bet #{bet.id}'s old card stays: {e}")
        return True

    # ---------------- Sticky cards ----------------

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """Count messages under each bet's card until the bet ends; enough of
        them send it again at the bottom."""
        if not self._sticky:
            return
        own = self.bot.user is not None and message.author.id == self.bot.user.id
        if own and message.interaction_metadata is None:
            return  # the bot's own posts, such as a card sent again
        for bet_id, sticky in list(self._sticky.items()):
            if sticky.channel_id != message.channel.id:
                continue
            sticky.seen += 1
            if sticky.seen >= rules.STICKY_AFTER and not sticky.moving:
                sticky.moving = True
                background.run(self._move_down(bet_id, sticky), f"Bet #{bet_id} card")

    async def _move_down(self, bet_id: int, sticky: Sticky) -> None:
        """Send a bet's card again at the bottom, once STICKY_GAP has passed
        since it last moved."""
        activity.start(activity.Activity(f"Moving bet #{bet_id}'s card down"))
        try:
            wait = rules.STICKY_GAP - (monotonic() - sticky.moved)
            if wait > 0:
                await asyncio.sleep(wait)
            if self._sticky.get(bet_id) is not sticky:
                return  # ended while waiting: its lock may be gone, keep it so
            async with self._lock(bet_id):
                if self._sticky.get(bet_id) is not sticky:
                    return  # the bet ended meanwhile
                if sticky.seen < rules.STICKY_AFTER:
                    return  # sent again meanwhile (betting closed): nothing under it
                bet = await self.service.repo.get(bet_id)
                if bet is None or bet.status != Status.OPEN:
                    self._sticky.pop(bet_id, None)
                    return
                # Reset first: messages sent during the send land under the
                # new card. A failed send waits STICKY_GAP too, not one a message.
                sticky.seen, sticky.moved = 0, monotonic()
                # Betting closed with no close repost yet: this one is it.
                closing = not bet.taking(self.service.clock())
                await self._send_again(bet, closing=closing)
        finally:
            sticky.moving = False

    def _lock(self, bet_id: int) -> asyncio.Lock:
        return self._locks.setdefault(bet_id, asyncio.Lock())


async def setup(bot) -> None:
    await bot.add_cog(Bets(bot))
