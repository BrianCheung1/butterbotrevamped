"""/bet: anyone opens a pool bet, their own question and answers or Win / Lose
on a saved Valorant player's next game; anyone bets from the card; whoever
opened it (or a mod) posts the result."""

import asyncio

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import embeds, lookup
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.logger import setup_logger
from butterbot.core.notice import Notice
from butterbot.core.replies import NO_PINGS, refuse
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.features.bets import rules, views
from butterbot.features.bets.repository import Bet, BetClosed
from butterbot.features.bets.rules import Status
from butterbot.features.bets.service import BetService, Closed, OwnBet, OwnGame
from butterbot.features.economy import hints
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import EconomyRefusals
from butterbot.features.economy.rules import IN_BLACKJACK
from butterbot.features.economy.views import AmountModal
from butterbot.features.valorant.api import ValorantError

logger = setup_logger("Bets")

NO_VALORANT = "The Valorant feature isn't running right now, so bets can't open."
NOT_SAVED = (
    "Pick a player from the list: bets are on players saved to the Valorant "
    "leaderboard. Look them up with `/valorant mmr` first to add them."
)
SERVER_ONLY = (
    "Bets run in a server the bot is in, so it can post the result. "
    "Add it with `/invite`."
)
TOOLS_FOR = "Only whoever opened this bet, or a mod, can use its tools."
YOUR_STAKE = "You have money on this bet, so someone else has to settle it."


class Bets(EconomyRefusals, commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: BetService = bot.bets
        self._drawn_closed: set[int] = set()  # cards redrawn once betting closed
        self._locks: dict[int, asyncio.Lock] = {}  # one card edit at a time

    async def cog_load(self) -> None:
        views.BetButton.handler = self.pressed
        self.bot.add_dynamic_items(views.BetButton)
        start_jobs(self.bot, self.settle_bets)

    async def cog_unload(self) -> None:
        views.BetButton.handler = None
        self.settle_bets.cancel()

    @property
    def valorant(self):
        """The Valorant feature's service (set by its cog): its saved players."""
        return getattr(self.bot, "valorant", None)

    # ---------------- Opening ----------------

    async def player_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        try:
            valorant = getattr(self.bot, "valorant", None)
            if valorant is None:
                return []
            typed = current.lower()
            found = []
            for p in await valorant.repo.all():  # names as Riot writes them
                shown = f"{p['name']}#{p['tag']}"
                if typed in shown.lower():
                    found.append(app_commands.Choice(name=shown, value=shown))
            return sorted(found, key=lambda c: c.name.lower())[:25]
        except Exception as e:  # autocomplete must never raise
            logger.warning(f"Bet player autocomplete failed: {e}")
            return []

    @app_commands.command(
        name="bet",
        description="Open a pool bet: your own question, or a Valorant player's next game.",
    )
    @app_commands.describe(
        player="A saved Valorant player for a Win / Lose bet; leave empty to write "
        "your own question and answers",
        minutes=f"How long betting stays open ({rules.WINDOW_MIN}-{rules.WINDOW_MAX}, "
        f"{rules.WINDOW} if empty)",
    )
    @app_commands.autocomplete(player=player_autocomplete)
    @app_commands.guild_only()
    async def bet(
        self,
        interaction: discord.Interaction,
        player: str | None = None,
        minutes: app_commands.Range[int, rules.WINDOW_MIN, rules.WINDOW_MAX]
        | None = None,
    ) -> None:
        # The card is edited for hours: the bot itself must be in the server
        # (not only installed by someone).
        if not interaction.is_guild_integration() or interaction.channel is None:
            await refuse(interaction, SERVER_ONLY)
            return
        await self.service.check_can_open(interaction.guild.id, interaction.user.id)
        if player is None:
            await interaction.response.send_modal(
                views.BetForm(lambda i, q, a: self._open_question(i, q, a, minutes))
            )
            return
        await self._open_valorant(interaction, player, minutes)

    async def _open_question(
        self, interaction: discord.Interaction, question: str, text: str, minutes
    ) -> None:
        if not question:
            await refuse(interaction, "Write the question the bet is about.")
            return
        try:
            answers = rules.parse_answers(text)
        except rules.BadAnswers as e:
            await refuse(interaction, str(e))
            return
        try:
            bet = await self.service.open(
                interaction.guild.id, interaction.channel.id, interaction.user.id,
                minutes=minutes, question=question, answers=answers,
            )  # fmt: skip
        except EconomyError as e:  # the limits, reached while the form was open
            await refuse(interaction, e.message)
            return
        await self._post(interaction, bet)

    async def _open_valorant(
        self, interaction: discord.Interaction, player: str, minutes
    ) -> None:
        valorant = self.valorant
        if valorant is None:
            await refuse(interaction, NO_VALORANT)
            return
        name, _, tag = player.lower().partition("#")
        saved = next(
            (
                p
                for p in await valorant.repo.all()
                if (p["name"].lower(), p["tag"].lower()) == (name, tag)
            ),
            None,
        )
        if saved is None:
            await refuse(interaction, NOT_SAVED)
            return
        await interaction.response.defer()
        # Their account tells the player apart (a /link), so they can only
        # bet on themselves to win. Unknown: no one is held to that.
        puuid = saved.get("puuid")
        if not puuid and valorant.api.configured:
            try:
                _, puuid = await valorant.locate(saved["name"], saved["tag"])
            except ValorantError as e:
                logger.info(f"[BET] no account for {saved['name']}: {e}")
        shown = f"{saved['name']}#{saved['tag']}"
        bet = await self.service.open(
            interaction.guild.id, interaction.channel.id, interaction.user.id,
            puuid or "", shown, minutes,
        )  # fmt: skip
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
        logger.info(f"[BET] #{bet.id} opened by {interaction.user.id}: {bet.sides}")

    # ---------------- The card's buttons ----------------

    async def pressed(
        self, interaction: discord.Interaction, bet_id: int, action: str
    ) -> None:
        bet = await self.service.repo.get(bet_id)
        if bet is None:
            await refuse(interaction, "This bet is gone.")
            return
        if action == views.MOD:
            await self._mod_tools(interaction, bet)
            return
        side = action.removeprefix(f"{views.STAKE}_")
        if side not in bet.sides:
            await refuse(interaction, "That button doesn't do anything any more.")
            return
        if not bet.taking(self.service.clock()):
            await refuse(interaction, BetClosed().message)
            await self._redraw(bet)
            return
        refusal = await self._cant_stake(interaction.user.id, bet, side)
        if refusal:  # before the form: no amount typed for nothing
            await refuse(interaction, refusal)
            return
        wallet = await self.bot.economy.repo.wallet(interaction.user.id)

        async def stake(submitted: discord.Interaction, text: str) -> None:
            await self._stake(submitted, bet_id, side, text)

        await interaction.response.send_modal(
            AmountModal(
                views.stake_title(bet, side),
                views.stake_description(bet, side, wallet),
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
        bet = await self.service.repo.get(bet_id)
        try:
            wallet = await self.service.place(
                bet_id, user_id, side, text, await self._is_player(user_id, bet)
            )
        except EconomyError as e:
            await refuse(
                interaction, await hints.explain(self.bot.economy.repo, user_id, e)
            )
            return
        async with self._lock(bet_id):  # card edits land in order, fresh
            bet = await self.service.repo.get(bet_id)
            stakes = await self.service.repo.stakes(bet_id)
            if bet.status != Status.OPEN:  # settled meanwhile: its card is drawn
                await interaction.response.defer()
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
        if not bet.taking(self.service.clock()):
            self._drawn_closed.discard(bet_id)  # closed meanwhile: the job redraws it
        await interaction.followup.send(
            embed=embeds.success(
                "Bet placed", description=views.placed_line(bet, side, amount, wallet)
            ),
            ephemeral=True,
        )

    async def _is_player(self, user_id: int, bet: Bet | None) -> bool:
        """They linked the Riot account a Valorant bet is on."""
        if bet is None or not bet.puuid:
            return False
        link = await self.bot.riot_links.get(user_id)
        return bool(link and link.valorant_puuid == bet.puuid)

    async def _cant_stake(self, user_id: int, bet: Bet, side: str) -> str | None:
        """Why they can't bet on this side, or None (place checks again)."""
        if bet.created_by == user_id:
            return OwnBet().message
        if side != rules.GOOD_SIDE and await self._is_player(user_id, bet):
            return OwnGame().message
        return None

    async def _mod_tools(self, interaction: discord.Interaction, bet: Bet) -> None:
        opener = interaction.user.id == bet.created_by
        if not opener and not is_owner_or_mod_check(interaction):
            await refuse(interaction, TOOLS_FOR)
            return
        if await self._has_stake(bet.id, interaction.user.id):
            await refuse(interaction, YOUR_STAKE)  # no settling a bet you're on
            return
        name = interaction.user.display_name

        async def act(click: discord.Interaction, run) -> None:
            """Each tool checks again: the mod may have bet since it opened."""
            if await self._has_stake(bet.id, click.user.id):
                await refuse(click, YOUR_STAKE)
                return
            await run(click)

        async def cancel(click: discord.Interaction) -> None:
            closed = await self.service.cancel(bet.id, name)
            await self._after_mod(click, tools, closed, "This bet is already closed.")

        async def close_betting(click: discord.Interaction) -> None:
            closed = await self.service.close_betting(bet.id)
            tools.bet = closed or await self.service.repo.get(bet.id) or tools.bet
            tools.notice = Notice.info(
                "🔒 Betting closed." if closed else "Betting had already closed."
            )
            await tools.show(click)  # answer first: the card edit can be slow
            if closed is not None:
                self._drawn_closed.add(bet.id)
                await self._redraw(closed)

        async def settle(click: discord.Interaction, winner: str) -> None:
            closed = await self.service.settle(bet.id, winner, name)
            await self._after_mod(
                click, tools, closed,
                "Betting is still open, or the bet is already closed.",
            )  # fmt: skip

        tools = views.ModTools(
            interaction.user.id, bet,
            lambda click: act(click, cancel),
            lambda click: act(click, close_betting),
            lambda click, winner: act(click, lambda c: settle(c, winner)),
            lambda: self.service.can_settle(tools.bet),
        )  # fmt: skip
        await tools.open(interaction, ephemeral=True)

    async def _has_stake(self, bet_id: int, user_id: int) -> bool:
        return any(s.user_id == user_id for s in await self.service.repo.stakes(bet_id))

    async def _after_mod(
        self, click, tools: views.ModTools, closed: Closed | None, failed: str
    ):
        if closed is None:
            tools.notice = Notice.info(failed)
            tools.bet = await self.service.repo.get(tools.bet.id) or tools.bet
        else:
            tools.notice = views.closed_notice(closed)
            tools.done = True
        await tools.show(click)
        if closed:
            self._drawn_closed.discard(closed.bet.id)
            logger.info(f"[BET] #{closed.bet.id} closed by a mod: {closed.bet.status}")
            await self._redraw(closed.bet, closed.result)

    # ---------------- Waiting bets ----------------

    @tasks.loop(minutes=rules.CHECK_EVERY)
    @keep_running
    async def settle_bets(self) -> None:
        """Takes the Bet buttons off closed bets; gives back bets no mod settled."""
        now = self.service.clock()
        for bet in await self.service.repo.waiting():
            if not bet.taking(now) and bet.id not in self._drawn_closed:
                self._drawn_closed.add(bet.id)  # the stake buttons go
                await self._redraw(bet)
        for closed in await self.service.give_back_forgotten():
            logger.info(f"[BET] #{closed.bet.id} given back: no result")
            self._drawn_closed.discard(closed.bet.id)
            await self._redraw(closed.bet, closed.result)

    @settle_bets.before_loop
    async def _before_settle(self) -> None:
        await self.bot.wait_until_ready()

    async def _redraw(self, bet: Bet, result=None) -> None:
        """Draw the bet's card again where it was posted."""
        if bet.message_id is None:
            return
        async with self._lock(bet.id):
            bet = await self.service.repo.get(bet.id) or bet  # as it is now
            try:
                channel = await lookup.find_postable(self.bot, bet.channel_id)
                stakes = await self.service.repo.stakes(bet.id)
                await channel.get_partial_message(bet.message_id).edit(
                    view=views.post(bet, stakes, self.service.clock(), result),
                    allowed_mentions=NO_PINGS,
                )
            except lookup.LOOKUP_ERRORS as e:
                logger.warning(f"Couldn't redraw bet #{bet.id}'s card: {e}")
        if bet.status != Status.OPEN:
            self._locks.pop(bet.id, None)  # nothing more to draw

    def _lock(self, bet_id: int) -> asyncio.Lock:
        return self._locks.setdefault(bet_id, asyncio.Lock())


async def setup(bot) -> None:
    await bot.add_cog(Bets(bot))
