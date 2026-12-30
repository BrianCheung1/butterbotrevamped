"""/bet valorant: a mod opens a pool bet on a saved Valorant player's next
Competitive game; anyone bets from the card; a job settles it from the game."""

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import embeds, lookup
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.logger import setup_logger
from butterbot.core.replies import NO_PINGS, refuse
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.features.bets import rules, views
from butterbot.features.bets.repository import Bet, BetClosed
from butterbot.features.bets.service import BetService, Closed
from butterbot.features.economy import hints
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import EconomyRefusals
from butterbot.features.economy.rules import IN_BLACKJACK
from butterbot.features.economy.views import AmountModal
from butterbot.features.valorant.api import ValorantError
from butterbot.features.valorant.rules import DEFAULT_REGION

logger = setup_logger("Bets")

NO_VALORANT = "Valorant isn't set up on this bot right now, so bets can't open."
NOT_SAVED = (
    "Pick a player from the list: bets are on players saved to the Valorant "
    "leaderboard. Look them up with `/valorant mmr` first to add them."
)
SERVER_ONLY = (
    "Bets run in a server the bot is in, so it can post the result. "
    "Add it with `/invite`."
)
MODS_ONLY = "Only mods can use a bet's tools."
NO_ACCOUNT = "Couldn't look up that player's account right now. Try again in a minute."
YOUR_STAKE = "You have money on this bet, so another mod has to cancel or settle it."


class Bets(EconomyRefusals, commands.Cog):
    group = app_commands.Group(
        name="bet",
        description="Pool bets on a player's next game",
        guild_only=True,
    )

    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: BetService = bot.bets
        self._drawn_closed: set[int] = set()  # cards redrawn once betting closed

    async def cog_load(self) -> None:
        views.BetButton.handler = self.pressed
        self.bot.add_dynamic_items(views.BetButton)
        start_jobs(self.bot, self.settle_bets)

    async def cog_unload(self) -> None:
        views.BetButton.handler = None
        self.settle_bets.cancel()

    @property
    def valorant(self):
        """The Valorant feature's service (set by its cog), or None."""
        service = getattr(self.bot, "valorant", None)
        return service if service is not None and service.api.configured else None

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

    @group.command(
        name="valorant", description="Open a bet on a player's next Valorant game."
    )
    @app_commands.describe(
        player="A saved player (from the Valorant leaderboard)",
        minutes=f"How long betting stays open ({rules.WINDOW_MIN}-{rules.WINDOW_MAX}, "
        f"{rules.WINDOW} if empty)",
    )
    @app_commands.autocomplete(player=player_autocomplete)
    @app_commands.check(is_owner_or_mod_check)
    async def valorant_bet(
        self,
        interaction: discord.Interaction,
        player: str,
        minutes: app_commands.Range[int, rules.WINDOW_MIN, rules.WINDOW_MAX]
        | None = None,
    ) -> None:
        valorant = self.valorant
        if valorant is None:
            await refuse(interaction, NO_VALORANT)
            return
        # The card is edited for hours: the bot itself must be in the server
        # (not only installed by someone).
        if not interaction.is_guild_integration() or interaction.channel is None:
            await refuse(interaction, SERVER_ONLY)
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
        try:
            region, puuid = await valorant.locate(saved["name"], saved["tag"])
        except ValorantError:  # the lookup is busy or down: the saved account
            region, puuid = DEFAULT_REGION, None
        puuid = puuid or saved.get("puuid")
        if not puuid:
            await refuse(interaction, NO_ACCOUNT)
            return
        shown = f"{saved['name']}#{saved['tag']}"
        bet = await self.service.open(
            interaction.guild.id, interaction.channel.id, interaction.user.id,
            puuid, shown, region, minutes,
        )  # fmt: skip
        message = await interaction.followup.send(
            view=views.post(bet, [], self.service.clock()), wait=True
        )
        await self.service.repo.set_message(bet.id, interaction.channel.id, message.id)
        logger.info(f"[BET] #{bet.id} opened on {shown} by {interaction.user.id}")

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
        if side not in rules.SIDES:
            await refuse(interaction, "That button doesn't do anything any more.")
            return
        if not bet.taking(self.service.clock()):
            await refuse(interaction, BetClosed().message)
            await self._redraw(bet)
            return
        wallet = await self.bot.economy.repo.wallet(interaction.user.id)

        async def stake(submitted: discord.Interaction, text: str) -> None:
            await self._stake(submitted, bet_id, side, text)

        await interaction.response.send_modal(
            AmountModal(
                f"Bet on {rules.SIDES[side]}",
                views.stake_description(side, wallet),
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
        link = await self.bot.riot_links.get(user_id)
        own = bool(link and bet and link.valorant_puuid == bet.puuid)
        try:
            wallet = await self.service.place(bet_id, user_id, side, text, own)
        except EconomyError as e:
            await refuse(
                interaction, await hints.explain(self.bot.economy.repo, user_id, e)
            )
            return
        stakes = await self.service.repo.stakes(bet_id)
        amount = sum(s.amount for s in stakes if s.user_id == user_id)
        logger.info(f"[BET] #{bet_id}: {user_id} on {side}, total {amount}")
        try:
            await interaction.response.edit_message(
                view=views.post(bet, stakes, self.service.clock()),
                allowed_mentions=NO_PINGS,
            )
        except discord.HTTPException as e:  # the stake itself went through
            logger.warning(f"Couldn't redraw bet #{bet_id} after a stake: {e}")
            await interaction.response.defer()
        if not bet.taking(self.service.clock()):
            self._drawn_closed.discard(bet_id)  # closed meanwhile: the job redraws it
        await interaction.followup.send(
            embed=embeds.success(
                "Bet placed", description=views.placed_line(side, amount, wallet)
            ),
            ephemeral=True,
        )

    async def _mod_tools(self, interaction: discord.Interaction, bet: Bet) -> None:
        if not is_owner_or_mod_check(interaction):
            await refuse(interaction, MODS_ONLY)
            return
        stakes = await self.service.repo.stakes(bet.id)
        if any(s.user_id == interaction.user.id for s in stakes):
            await refuse(interaction, YOUR_STAKE)  # no settling a bet you're on
            return
        name = interaction.user.display_name

        async def cancel(click: discord.Interaction) -> None:
            closed = await self.service.cancel(bet.id, name)
            await self._after_mod(click, tools, closed, "↩️ Every stake was given back.")

        async def settle(click: discord.Interaction, winner: str) -> None:
            closed = await self.service.settle_by_hand(bet.id, winner, name)
            await self._after_mod(
                click, tools, closed, f"✅ Settled: **{rules.SIDES[winner]}**."
            )

        tools = views.ModTools(
            interaction.user.id, bet, cancel, settle,
            lambda: self.service.can_settle_by_hand(bet),
        )  # fmt: skip
        await tools.open(interaction, ephemeral=True)

    async def _after_mod(
        self, click, tools: views.ModTools, closed: Closed | None, done: str
    ):
        tools.notice = done if closed else "This bet is already closed."
        await tools.show(click)
        if closed:
            self._drawn_closed.discard(closed.bet.id)
            logger.info(f"[BET] #{closed.bet.id} closed by a mod: {closed.bet.status}")
            await self._redraw(closed.bet, closed.result)

    # ---------------- Settling ----------------

    @tasks.loop(minutes=rules.CHECK_EVERY)
    @keep_running
    async def settle_bets(self) -> None:
        """Pays out bets on Valorant games once the game is over."""
        valorant = self.valorant
        now = self.service.clock()
        for bet in await self.service.repo.waiting():
            if not bet.taking(now) and bet.id not in self._drawn_closed:
                self._drawn_closed.add(bet.id)  # the stake buttons go
                await self._redraw(bet)

        async def find_game(bet: Bet) -> dict | None:
            if valorant is None:  # not set up: stakes go back after the wait
                return None
            try:
                return await valorant.game_after(
                    bet.puuid, bet.region, bet.opened_at - rules.EARLY_START
                )
            except Exception as e:  # tried again next run
                logger.warning(f"[BET] couldn't read #{bet.id}'s game: {e}")
                return None

        for closed in await self.service.settle_due(find_game):
            logger.info(
                f"[BET] #{closed.bet.id} {closed.bet.status}: {closed.bet.winner}"
            )
            self._drawn_closed.discard(closed.bet.id)
            await self._redraw(closed.bet, closed.result)

    @settle_bets.before_loop
    async def _before_settle(self) -> None:
        await self.bot.wait_until_ready()

    async def _redraw(self, bet: Bet, result=None) -> None:
        """Draw the bet's card again where it was posted."""
        if bet.message_id is None:
            return
        try:
            channel = await lookup.find_postable(self.bot, bet.channel_id)
            stakes = await self.service.repo.stakes(bet.id)
            await channel.get_partial_message(bet.message_id).edit(
                view=views.post(bet, stakes, self.service.clock(), result),
                allowed_mentions=NO_PINGS,
            )
        except lookup.LOOKUP_ERRORS as e:
            logger.warning(f"Couldn't redraw bet #{bet.id}'s card: {e}")


async def setup(bot) -> None:
    await bot.add_cog(Bets(bot))
