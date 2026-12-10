"""/lottery: a panel to buy tickets, and the draw at midnight UTC."""

import datetime

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import embeds
from butterbot.core.embeds import Icon, money
from butterbot.core.logger import setup_logger
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import explain
from butterbot.features.lottery import rules
from butterbot.features.lottery.repository import Draw
from butterbot.features.lottery.service import LotteryService, LotteryStatus

logger = setup_logger("Lottery")

TICKET = "🎟️"
ANNOUNCE_IN = "leaderboard_announcements_channel_id"


def how_it_works() -> str:
    return (
        f"Tickets cost **{money(rules.TICKET_PRICE)}**. At midnight UTC one ticket "
        f"wins the pot: **{100 - rules.HOUSE_CUT_PERCENT}%** of what every ticket "
        f"cost. More tickets, better odds. Up to {rules.MAX_TICKETS} each a day."
    )


def lottery_embed(
    user: discord.abc.User, status: LotteryStatus, notice: str | None = None
) -> discord.Embed:
    lines = [notice, ""] if notice else []
    lines.append(how_it_works())
    embed = embeds.info(
        f"{TICKET} Daily lottery", description="\n".join(lines), user=user
    )
    embed.add_field(name=f"{Icon.WALLET} Pot", value=f"**{money(status.pot)}**")
    embed.add_field(
        name=f"{TICKET} Tickets sold",
        value=f"{status.tickets:,} • {status.players} player(s)",
    )
    embed.add_field(name=f"{Icon.TIME} Draw", value=embeds.relative(status.draws_at))
    mine = (
        f"**{status.mine}** ticket(s) • {status.chance:.1%} chance to win"
        if status.mine
        else "None yet"
    )
    embed.add_field(name="🎯 Yours", value=mine, inline=False)
    if status.last:
        last = status.last
        embed.add_field(
            name=f"{Icon.WIN} Last draw",
            value=(
                f"<@{last.winner_id}> won **{money(last.pot)}** with "
                f"{last.tickets:,} ticket(s) sold ({last.draw_date})"
            ),
            inline=False,
        )
    embed.set_footer(text=f"Wallet {money(status.wallet)}")
    return embed


def draw_embed(draw: Draw) -> discord.Embed:
    return embeds.success(
        f"{TICKET} Lottery winner",
        description=(
            f"<@{draw.winner_id}> won **{money(draw.pot)}**!\n"
            f"-# {draw.tickets:,} ticket(s) from {draw.players} player(s) • "
            "Buy tickets for tonight's draw with /lottery"
        ),
    )


class TicketModal(discord.ui.Modal, title="Buy lottery tickets"):
    count = discord.ui.TextInput(
        label="How many tickets?",
        placeholder=f"1 to {rules.MAX_TICKETS}",
        max_length=3,
    )

    def __init__(self, panel: "LotteryPanel") -> None:
        super().__init__()
        self.panel = panel

    async def on_submit(self, interaction: discord.Interaction) -> None:
        text = self.count.value.strip()
        count = int(text) if text.isdigit() else 0
        await self.panel.buy(interaction, count)


class LotteryPanel(discord.ui.View):
    def __init__(
        self,
        service: LotteryService,
        user: discord.abc.User,
        status: LotteryStatus,
        busy=lambda user_id: False,
    ) -> None:
        super().__init__(timeout=300)
        self.service, self.user, self.status, self.busy = service, user, status, busy
        self._sync()

    def _sync(self) -> None:
        left = rules.MAX_TICKETS - self.status.mine
        afford = self.status.wallet // rules.TICKET_PRICE
        self.buy_one.disabled = left < 1 or afford < 1
        self.buy_ten.disabled = left < 10 or afford < 10
        self.buy_some.disabled = left < 1 or afford < 1

    def embed(self, notice: str | None = None) -> discord.Embed:
        return lottery_embed(self.user, self.status, notice)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.user.id:
            return True
        await interaction.response.send_message(
            embed=embeds.error_embed("Run `/lottery` to buy your own tickets."),
            ephemeral=True,
        )
        return False

    async def buy(self, interaction: discord.Interaction, count: int) -> None:
        user_id = self.user.id
        if self.busy(user_id):
            notice = "❌ You're in a Blackjack game! Finish that first."
        elif count < 1:
            notice = f"❌ Type a number of tickets from 1 to {rules.MAX_TICKETS}."
        else:
            try:
                held, _ = await self.service.buy(user_id, count)
                logger.info(f"[LOTTERY] {user_id} bought {count}, holds {held}")
                notice = f"✅ You have **{held}** ticket(s) in tonight's draw."
            except EconomyError as e:
                notice = f"❌ {await explain(self.service.repo.economy, user_id, e)}"
        self.status = await self.service.status(user_id)
        self._sync()
        await interaction.response.edit_message(embed=self.embed(notice), view=self)

    @discord.ui.button(label="Buy 1", emoji=TICKET, style=discord.ButtonStyle.primary)
    async def buy_one(self, interaction: discord.Interaction, button) -> None:
        await self.buy(interaction, 1)

    @discord.ui.button(label="Buy 10", emoji=TICKET, style=discord.ButtonStyle.primary)
    async def buy_ten(self, interaction: discord.Interaction, button) -> None:
        await self.buy(interaction, 10)

    @discord.ui.button(label="Buy…", style=discord.ButtonStyle.secondary)
    async def buy_some(self, interaction: discord.Interaction, button) -> None:
        await interaction.response.send_modal(TicketModal(self))

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True


class Lottery(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: LotteryService = bot.lottery

    async def cog_load(self) -> None:
        self.midnight_draw.start()

    async def cog_unload(self) -> None:
        self.midnight_draw.cancel()

    @app_commands.command(
        name="lottery", description="Buy tickets for tonight's lottery draw."
    )
    async def lottery(self, interaction: discord.Interaction) -> None:
        status = await self.service.status(interaction.user.id)
        panel = LotteryPanel(
            self.service,
            interaction.user,
            status,
            busy=lambda user_id: user_id in self.bot.active_blackjack_players,
        )
        await interaction.response.send_message(
            embed=panel.embed(), view=panel, ephemeral=True
        )

    async def hold_draws(self) -> None:
        for draw in await self.service.draw_due():
            logger.info(
                f"[LOTTERY] {draw.draw_date}: {draw.winner_id} won {draw.pot} "
                f"({draw.tickets} tickets)"
            )
            await self.bot.channels.broadcast(self.bot, ANNOUNCE_IN, draw_embed(draw))
            await self._tell_winner(draw)

    async def _tell_winner(self, draw: Draw) -> None:
        try:
            user = await self.bot.fetch_user(draw.winner_id)
            await user.send(embed=draw_embed(draw))
        except discord.HTTPException as e:
            logger.warning(f"Couldn't DM the lottery winner {draw.winner_id}: {e}")

    # Runs just after midnight so the day's tickets are all in, and on start
    # (the loop's first run) to hold draws missed while the bot was offline.
    @tasks.loop(time=datetime.time(0, 0, 5, tzinfo=datetime.UTC))
    async def midnight_draw(self) -> None:
        await self.hold_draws()

    @midnight_draw.before_loop
    async def _ready(self) -> None:
        await self.bot.wait_until_ready()
        await self.hold_draws()  # catch up on missed draws


async def setup(bot) -> None:
    await bot.add_cog(Lottery(bot))
