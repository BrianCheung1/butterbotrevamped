"""The lottery's embeds (the panel, the draw announcement and the /daily
line) and its panels: the public one everyone sees and each player's private one."""

from collections.abc import Awaitable, Callable

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color, Icon, money
from butterbot.core.logger import setup_logger
from butterbot.core.notice import Notice
from butterbot.core.views import OwnedView
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import explain
from butterbot.features.economy.rules import IN_BLACKJACK
from butterbot.features.economy.views import FORM_TIMEOUT
from butterbot.features.lottery import rules
from butterbot.features.lottery.repository import Activity, Draw
from butterbot.features.lottery.service import DrawResult, LotteryService, LotteryStatus

TICKET = "🎟️"
JACKPOT = "💎"
FREE = "🎫"

logger = setup_logger("Lottery")


def how_it_works() -> str:
    return (
        f"Tickets cost **{money(rules.TICKET_PRICE)}**. The draw is "
        f"{embeds.nightly()}: each ticket has a **1 in {rules.WIN_ODDS}** chance to hit the {JACKPOT} jackpot. "
        "Most nights nobody hits and it rolls over, growing by "
        f"**{rules.JACKPOT_SHARE_PERCENT}% of every ticket sold**. If more than one "
        "ticket hits, the jackpot is split.\n"
        f"-# Buy up to {rules.MAX_TICKETS} a day. Every `/daily` saves you a free "
        f"ticket; use up to {rules.MAX_FREE_PER_DRAW} a night. Free tickets can hit "
        "but don't grow the jackpot."
    )


def tickets_text(entry) -> str:
    free = f" ({entry.free} free)" if entry.free else ""
    return f"**{entry.tickets}** ticket(s){free}"


def percent(chance: float) -> str:
    return f"{chance:.2%}" if chance < 0.1 else f"{chance:.1%}"


def jackpot_text(status: LotteryStatus) -> str:
    """The jackpot, and how it's made up: what it started tonight at, plus what
    tonight's tickets added."""
    start = "rolled over" if status.rolled_over else "to start"
    return (
        f"**{money(status.jackpot)}**\n"
        f"{money(status.carried)} {start}\n"
        f"+ {money(status.from_tickets)} from {status.paid_tickets:,} ticket(s) tonight\n"
        f"-# Each ticket bought adds {money(rules.jackpot_cut(1))}"
    )


def saved_text(status: LotteryStatus) -> str:
    if status.saved:
        return f"**{status.saved}**\n-# Use them with the buttons below"
    return "None\n-# Claim `/daily` to save one a day"


def winners_text(draw: Draw) -> str:
    return ", ".join(
        f"<@{user_id}> ({money(amount)})" for user_id, amount in draw.winners
    )


def last_draw_text(last: Draw) -> str:
    if last.winners:
        return f"{JACKPOT} Hit! {winners_text(last)}"
    return f"Nobody hit the {money(last.jackpot)} jackpot, so it rolled over."


def lottery_embed(
    user: discord.abc.User, status: LotteryStatus, notice: Notice | None = None
) -> discord.Embed:
    """A player's private panel: what just happened, their tickets, chance,
    saved free tickets and wallet. The jackpot and the rest are on the public
    panel."""
    embed = embeds.make(
        f"{TICKET} Your lottery tickets",
        description=notice.text if notice else None,
        color=notice.color if notice else Color.INFO,
        user=user,
    )
    mine = status.mine
    embed.add_field(
        name="🎯 Tonight",
        value=(
            f"{tickets_text(mine)}\n{percent(status.chance)} chance to hit"
            if mine.tickets
            else "No tickets yet.\nBuy one, or use a free one!"
        ),
    )
    embed.add_field(
        name="🛒 Bought today",
        value=f"**{mine.paid}** / {rules.MAX_TICKETS}\n"
        f"-# {money(rules.TICKET_PRICE)} each",
    )
    embed.add_field(name=f"{FREE} Saved free tickets", value=saved_text(status))
    embed.add_field(name=f"{Icon.WALLET} Wallet", value=f"**{money(status.wallet)}**")
    return embed


def activity_line(a: Activity) -> str:
    """One purchase, without saying who: players see the action, not names."""
    when = embeds.relative(a.at)
    parts = []
    if a.paid:
        parts.append(f"{TICKET} Someone bought **{a.paid}** ticket(s)")
    if a.free:
        parts.append(f"{FREE} Someone used **{a.free}** free ticket(s)")
    return f"{' and '.join(parts)} • {when}"


def winners_list(winners: list[tuple[str, int, int]]) -> str:
    return "\n".join(
        f"<@{user_id}> won **{money(amount)}** • {date}"
        for date, user_id, amount in winners
    )


def public_embed(
    status: LotteryStatus,
    activity: list[Activity],
    closed: bool = False,
    winners: list[tuple[str, int, int]] = (),
) -> discord.Embed:
    """The panel everyone in the channel sees."""
    embed = embeds.info(
        f"{TICKET} Daily lottery",
        description=(
            f"Each ticket has a **1 in {rules.WIN_ODDS}** chance to hit the "
            f"{JACKPOT} jackpot {embeds.nightly()}. Most nights nobody hits and it "
            "rolls over, growing with every ticket bought.\n"
            "-# Press a button below: only you see your tickets and purchases."
        ),
    )
    embed.add_field(name=f"{JACKPOT} Jackpot", value=jackpot_text(status))
    embed.add_field(
        name=f"{TICKET} Tonight",
        value=(
            f"{status.tickets:,} ticket(s) from {status.players} player(s)\n"
            f"{percent(status.chance_anyone)} chance someone hits"
        ),
    )
    embed.add_field(name=f"{Icon.TIME} Draw", value=embeds.relative(status.draws_at))
    embed.add_field(
        name="📣 Recent activity",
        value="\n".join(activity_line(a) for a in activity)
        or "Nobody has joined tonight's draw yet. Be the first!",
        inline=False,
    )
    if status.last:
        embed.add_field(
            name="🗓️ Last draw", value=last_draw_text(status.last), inline=False
        )
    if winners:
        embed.add_field(
            name="🏆 Past jackpots", value=winners_list(winners), inline=False
        )
    if closed:
        embed.set_footer(
            text="This panel has stopped updating. Run /lottery for the latest."
        )
    else:
        embed.set_footer(text="Updates live as people buy")
    return embed


def draw_embed(result: DrawResult) -> discord.Embed:
    draw = result.draw
    if draw.winners:
        if len(draw.winners) == 1:
            [(user_id, amount)] = draw.winners
            won = f"<@{user_id}> hit the jackpot and won **{money(amount)}**!"
        else:
            won = (
                f"{len(draw.winners)} tickets hit and split the "
                f"**{money(draw.jackpot)}** jackpot: {winners_text(draw)}"
            )
        embed = embeds.success(f"{JACKPOT} JACKPOT!", description=won)
        next_line = f"The jackpot starts again at **{money(result.jackpot_now)}**."
    else:
        embed = embeds.info(
            f"{TICKET} No jackpot tonight",
            description=(
                f"Nobody hit the **{money(draw.jackpot)}** jackpot, so it rolls over."
            ),
        )
        next_line = f"Tonight's jackpot: **{money(result.jackpot_now)}**."
    embed.add_field(
        name=f"{TICKET} Tickets",
        value=f"{draw.tickets:,} from {draw.players} player(s)",
    )
    embed.add_field(
        name="Tonight's draw",
        value=(
            f"{JACKPOT} {next_line}\n"
            f"Every ticket bought adds {money(rules.jackpot_cut(1))} to it.\n"
            "-# Use your free tickets from `/daily`, or buy more with `/lottery`"
        ),
        inline=False,
    )
    return embed


def daily_line(status: LotteryStatus, new: bool = True) -> str:
    """For the /daily card: the free ticket (`new` if it was just saved),
    tonight's tickets and the jackpot."""
    saved = (
        f"{FREE} Free ticket saved (you have **{status.saved}**)"
        if new
        else f"{FREE} Saved free tickets: **{status.saved}**"
    )
    tonight = (
        f" • In tonight's draw: **{status.mine.tickets}**"
        if status.mine.tickets
        else ""
    )
    return (
        f"{saved}{tonight} • {JACKPOT} Jackpot **{money(status.jackpot)}**\n"
        f"-# Use it or buy more in `/lottery`: each ticket has a 1 in "
        f"{rules.WIN_ODDS} chance to hit"
    )


# ---------------- Panels ----------------


Changed = Callable[[], Awaitable[None]]


async def nothing_changed() -> None:
    pass


def adopt_nothing(pressed: discord.Interaction) -> None:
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


def can_buy_line(status: LotteryStatus) -> str:
    """How many more tickets the player can buy, under the form's number box."""
    left, afford = rules.room(status.mine.paid, status.wallet)
    return (
        f"You can buy {left} more today • You can afford {afford:,} • "
        f"{money(rules.TICKET_PRICE)} each"
    )


class TicketModal(discord.ui.Modal, title="Buy lottery tickets"):
    def __init__(self, on_count, status: LotteryStatus) -> None:
        super().__init__(timeout=FORM_TIMEOUT)
        self.on_count = on_count
        self.count = discord.ui.TextInput(
            placeholder=f"1 to {rules.MAX_TICKETS}", max_length=3
        )
        self.add_item(
            discord.ui.Label(
                text="How many tickets?",
                description=can_buy_line(status),
                component=self.count,
            )
        )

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
        left, afford = rules.room(self.status.mine.paid, self.status.wallet)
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
        await interaction.response.send_modal(TicketModal(self.buy, self.status))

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

    def __init__(
        self,
        service: LotteryService,
        busy: Callable[[int], bool] = lambda user_id: False,
        on_change: Changed = nothing_changed,
        adopt: Callable[[discord.Interaction], None] = adopt_nothing,
    ) -> None:
        """`adopt(interaction)` runs on every click, before anything changes:
        the cog then updates the clicked panel too (one posted before a
        restart is otherwise forgotten)."""
        super().__init__(timeout=None)
        self.service, self.busy, self.on_change = service, busy, on_change
        self.adopt = adopt

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        self.adopt(interaction)  # every button, the private panel's buys too
        return True

    async def act(
        self, interaction: discord.Interaction, buy: int = 0, free: int = 0
    ) -> None:
        """A button: do it, then answer with the presser's private panel."""
        user = interaction.user
        notice = None
        if await self.service.catch_up_daily_ticket(user.id):
            notice = Notice.info(
                f"{FREE} You claimed `/daily` today, so a free ticket was saved for you."
            )
        if buy:
            notice = await buy_notice(self.service, user.id, buy, self.busy(user.id))
        elif free:
            notice = await free_notice(self.service, user.id, free)
        panel = LotteryPanel(
            self.service,
            user,
            await self.service.status(user.id),
            busy=self.busy,
            on_change=self.on_change,
        )
        await interaction.response.send_message(
            embed=panel.embed(notice), view=panel, ephemeral=True
        )
        if notice and notice.succeeded:
            await self.on_change()

    @discord.ui.button(
        label="Buy 1",
        emoji=TICKET,
        style=discord.ButtonStyle.primary,
        custom_id="lottery:buy1",
    )
    async def buy_one(self, interaction: discord.Interaction, button) -> None:
        await self.act(interaction, buy=1)

    @discord.ui.button(
        label="Buy 10",
        emoji=TICKET,
        style=discord.ButtonStyle.primary,
        custom_id="lottery:buy10",
    )
    async def buy_ten(self, interaction: discord.Interaction, button) -> None:
        await self.act(interaction, buy=10)

    @discord.ui.button(
        label="Buy…", style=discord.ButtonStyle.secondary, custom_id="lottery:buy"
    )
    async def buy_some(self, interaction: discord.Interaction, button) -> None:
        async def bought(modal_interaction, count: int) -> None:
            await self.act(modal_interaction, buy=max(count, 0) or -1)

        status = await self.service.status(interaction.user.id)
        await interaction.response.send_modal(TicketModal(bought, status))

    @discord.ui.button(
        label="Use free tickets",
        emoji=FREE,
        style=discord.ButtonStyle.success,
        custom_id="lottery:free",
    )
    async def use_free(self, interaction: discord.Interaction, button) -> None:
        await self.act(interaction, free=rules.MAX_FREE_PER_DRAW)

    @discord.ui.button(
        label="My tickets",
        emoji="🎯",
        style=discord.ButtonStyle.secondary,
        custom_id="lottery:mine",
    )
    async def mine(self, interaction: discord.Interaction, button) -> None:
        await self.act(interaction)
