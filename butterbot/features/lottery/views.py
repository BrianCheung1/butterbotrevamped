"""The lottery's panels (V2: the public one everyone sees and each player's
private one), the draw announcement and the /daily line."""

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from functools import partial

import discord

from butterbot.core import embeds, layout
from butterbot.core.clock import parse_stored_time
from butterbot.core.embeds import Color, Icon, money, plural
from butterbot.core.layout import LastingLayout, OwnedLayout
from butterbot.core.logger import setup_logger
from butterbot.core.notice import Notice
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
    return f"**{plural(entry.tickets, 'ticket')}**{free}"


def percent(chance: float) -> str:
    return f"{chance:.2%}" if chance < 0.1 else f"{chance:.1%}"


def jackpot_text(status: LotteryStatus) -> str:
    """The jackpot, and how it's made up: what it started tonight at, plus what
    tonight's bought tickets added (free ones add nothing)."""
    start = "rolled over" if status.rolled_over else "to start"
    return (
        f"**{JACKPOT} Jackpot {money(status.jackpot)}**\n"
        f"{money(status.carried)} {start} + {money(status.from_tickets)} from "
        f"{plural(status.paid_tickets, 'bought ticket')} tonight\n"
        f"-# Each ticket bought adds {money(rules.jackpot_cut(1))}"
    )


def tonight_text(status: LotteryStatus) -> str:
    """Every ticket in tonight's draw: the bought ones above plus free ones."""
    free = status.tickets - status.paid_tickets
    extra = f" ({free:,} free)" if free else ""
    return (
        f"**{TICKET} Tonight** {plural(status.tickets, 'ticket')}{extra} from "
        f"{plural(status.players, 'player')} • "
        f"{percent(status.chance_anyone)} chance someone hits\n"
        f"**{Icon.TIME} Draw** {embeds.when(status.draws_at)}"
    )


def saved_text(status: LotteryStatus) -> str:
    if status.saved:
        return f"**{status.saved}** • use them with the buttons below"
    return "None • claim `/daily` to save one a day"


def winners_text(draw: Draw) -> str:
    return ", ".join(
        f"<@{user_id}> ({money(amount)})" for user_id, amount in draw.winners
    )


def last_draw_text(last: Draw) -> str:
    if last.winners:
        return f"{JACKPOT} Hit! {winners_text(last)}"
    return f"Nobody hit the {money(last.jackpot)} jackpot, so it rolled over."


def drawn_on(draw_date: str) -> datetime:
    """When a draw happened: the midnight (UTC) that ends its day."""
    return parse_stored_time(draw_date) + timedelta(days=1)


def ticket_card(
    status: LotteryStatus, notice: Notice | None = None
) -> discord.ui.Container:
    """A player's private panel: what just happened, their tickets, chance,
    saved free tickets and wallet. The jackpot and the rest are on the public
    panel."""
    mine = status.mine
    tonight = (
        f"{tickets_text(mine)} • {percent(status.chance)} chance to hit"
        if mine.tickets
        else "No tickets yet: buy one, or use a free one!"
    )
    items: list[discord.ui.Item] = [layout.heading(f"{TICKET} Your lottery tickets")]
    if notice:
        items.append(layout.text(notice.text))
    items += [
        layout.divider(),
        layout.text(
            f"🎯 Tonight: {tonight}\n"
            f"🛒 Bought today: **{mine.paid}** / {rules.MAX_TICKETS}\n"
            f"{FREE} Saved free tickets: {saved_text(status)}\n"
            f"{Icon.WALLET} Wallet: **{money(status.wallet)}**"
        ),
    ]
    return layout.card(*items, color=notice.color if notice else Color.INFO)


def activity_line(a: Activity) -> str:
    """One purchase, without saying who: players see the action, not names."""
    when = embeds.relative(a.at)
    parts = []
    if a.paid:
        parts.append(f"{TICKET} Someone bought **{plural(a.paid, 'ticket')}**")
    if a.free:
        parts.append(f"{FREE} Someone used **{plural(a.free, 'free ticket')}**")
    return f"{' and '.join(parts)} • {when}"


def winners_list(winners: list[tuple[str, int, int]]) -> str:
    return "\n".join(
        f"<@{user_id}> won **{money(amount)}** • {embeds.date(drawn_on(date))}"
        for date, user_id, amount in winners
    )


def public_card(
    status: LotteryStatus,
    activity: list[Activity],
    closed: bool = False,
    winners: list[tuple[str, int, int]] = (),
) -> discord.ui.Container:
    """The panel everyone in the channel sees."""
    items: list[discord.ui.Item] = [
        layout.heading(f"{TICKET} Daily lottery"),
        layout.text(
            f"Each ticket has a **1 in {rules.WIN_ODDS}** chance to hit the "
            f"{JACKPOT} jackpot {embeds.nightly()}. Most nights nobody hits and it "
            "rolls over, growing with every ticket bought.\n"
            "-# Press a button below: only you see your tickets and purchases."
        ),
        layout.divider(),
        layout.text(jackpot_text(status)),
        layout.text(tonight_text(status)),
        layout.divider(),
        layout.text(
            "**📣 Recent activity**\n"
            + (
                "\n".join(activity_line(a) for a in activity)
                or "Nobody has joined tonight's draw yet. Be the first!"
            )
        ),
    ]
    if status.last or winners:  # past draws, apart from tonight's
        items.append(layout.divider())
    if status.last:
        items.append(layout.text(f"**🗓️ Last draw**\n{last_draw_text(status.last)}"))
    if winners:
        items.append(layout.text(f"**🏆 Past jackpots**\n{winners_list(winners)}"))
    items.append(
        layout.small(
            "This panel has stopped updating. Run /lottery for the latest."
            if closed
            else "Updates live as people buy"
        )
    )
    return layout.card(*items)


def draw_card(result: DrawResult) -> layout.Still:
    """The nightly draw: posted to each server and sent to each winner."""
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
        title, color = f"{JACKPOT} JACKPOT!", Color.SUCCESS
        next_line = f"The jackpot starts again at **{money(result.jackpot_now)}**."
    else:
        title, color = f"{TICKET} No jackpot tonight", Color.INFO
        won = f"Nobody hit the **{money(draw.jackpot)}** jackpot, so it rolls over."
        next_line = f"Tonight's jackpot: **{money(result.jackpot_now)}**."
    return layout.Still(
        layout.card(
            layout.heading(title),
            layout.text(won),
            layout.text(
                f"**{TICKET} Tickets** {draw.tickets:,} from "
                f"{embeds.plural(draw.players, 'player')}"
            ),
            layout.divider(),
            layout.text(
                f"**Tonight's draw**\n{JACKPOT} {next_line}\n"
                f"Every ticket bought adds {money(rules.jackpot_cut(1))} to it."
            ),
            layout.small(
                "Use your free tickets from `/daily`, or buy more with `/lottery`"
            ),
            color=color,
        )
    )


DAILY_TITLE = f"{TICKET} Lottery"


def daily_line(status: LotteryStatus, new: bool = True) -> str:
    """For the /daily card's Lottery section: the free ticket (`new` if it
    was just saved, "+1"), tonight's tickets and tonight's jackpot."""
    if new:
        saved = (
            f"{FREE} **+1 free ticket** • you now have "
            f"**{plural(status.saved, 'free ticket')}** saved"
        )
    else:
        saved = f"{FREE} Saved free tickets: **{status.saved}**"
    lines = [saved]
    if status.mine.tickets:
        lines.append(
            f"{TICKET} In tonight's draw: **{plural(status.mine.tickets, 'ticket')}**"
        )
    lines.append(f"{JACKPOT} Tonight's lottery jackpot is **{money(status.jackpot)}**")
    lines.append(
        f"-# Use them in `/lottery`: each ticket has a 1 in {rules.WIN_ODDS} "
        "chance to hit"
    )
    return "\n".join(lines)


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
    return Notice.success(
        f"You've bought **{plural(bought, 'ticket')}** for tonight's draw."
    )


async def free_notice(service: LotteryService, user_id: int, count: int) -> Notice:
    """Use saved free tickets; what to tell the player."""
    if count < 1:  # the form's number wasn't one
        return Notice.failure(
            f"Write how many free tickets to use, from 1 to {rules.MAX_FREE_PER_DRAW}."
        )
    try:
        used = await service.use_free(user_id, count)
    except EconomyError as e:
        return Notice.failure(str(e))
    logger.info(f"[LOTTERY] {user_id} used {plural(used, 'free ticket')}")
    return Notice.success(
        f"You've put **{plural(used, 'free ticket')}** into tonight's draw."
    )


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


def free_left(status: LotteryStatus) -> int:
    """Saved free tickets that can still go into tonight's draw."""
    return rules.can_use_free(status.saved, status.mine.free, rules.MAX_FREE_PER_DRAW)


class FreeTicketModal(discord.ui.Modal, title="Use free tickets"):
    """How many saved free tickets to put into tonight's draw."""

    def __init__(self, on_count, status: LotteryStatus) -> None:
        super().__init__(timeout=FORM_TIMEOUT)
        self.on_count = on_count
        most = max(free_left(status), 1)
        self.count = discord.ui.TextInput(
            placeholder=f"1 to {most}", default=str(most), max_length=3
        )
        self.add_item(
            discord.ui.Label(
                text="How many free tickets?",
                description=(
                    f"You have {status.saved} saved • up to "
                    f"{rules.MAX_FREE_PER_DRAW} a night, {free_left(status)} left tonight"
                ),
                component=self.count,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        text = self.count.value.strip()
        await self.on_count(interaction, int(text) if text.isdigit() else -1)


def buy_label(count: int) -> str:
    """'Buy 10 · $10,000': the button says what it costs."""
    return f"Buy {count} · {money(count * rules.TICKET_PRICE)}"


BUY_SOME = "Buy amount…"
USE_SOME = "Use amount…"


class LotteryPanel(OwnedLayout):
    """One player's private panel: their tickets, chance and saved tickets."""

    def __init__(
        self,
        service: LotteryService,
        user: discord.abc.User,
        status: LotteryStatus,
        busy=lambda user_id: False,
        on_change: Changed = nothing_changed,
        notice: Notice | None = None,
    ) -> None:
        super().__init__(
            user.id, hint="Run `/lottery` to buy your own tickets.", timeout=300
        )
        self.service, self.user, self.status, self.busy = service, user, status, busy
        self.on_change, self.notice = on_change, notice

    def draw(self) -> None:
        left, afford = rules.room(self.status.mine.paid, self.status.wallet)
        can = min(left, afford)
        left = free_left(self.status)
        buy, use = partial(partial, self.buy), partial(partial, self.use_free)

        primary, green = discord.ButtonStyle.primary, discord.ButtonStyle.success
        self.add_item(ticket_card(self.status, self.notice))
        self.add_item(
            layout.row(
                layout.button(buy_label(1), buy(count=1) if can >= 1 else None,
                              emoji=TICKET, style=primary),
                layout.button(buy_label(10), buy(count=10) if can >= 10 else None,
                              emoji=TICKET, style=primary),
                layout.button(BUY_SOME, self.ask if can >= 1 else None),
            )
        )  # fmt: skip
        every = f"Use all {left} free" if left > 1 else "Use all free"
        self.add_item(
            layout.row(
                layout.button("Use 1 free", use(count=1) if left >= 1 else None,
                              emoji=FREE, style=green),
                layout.button(USE_SOME, self.ask_free if left >= 2 else None),
                layout.button(every, use(count=left) if left >= 2 else None,
                              emoji=FREE, style=green),
            )
        )  # fmt: skip

    async def ask(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(TicketModal(self.buy, self.status))

    async def ask_free(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(
            FreeTicketModal(self.use_free, self.status)
        )

    async def _show(self, interaction: discord.Interaction, notice: Notice) -> None:
        self.status = await self.service.status(self.user.id)
        self.notice = notice
        await self.show(interaction)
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


class PublicPanel(LastingLayout):
    """The panel everyone sees. Its buttons work for anyone, and answer only
    the person who pressed them. Lasting, so it still works after a restart.
    Without a card (`card=None`) it's only the buttons: the copy cog_load
    registers so old posts' clicks arrive. Closed: the card, no buttons."""

    def __init__(
        self,
        service: LotteryService,
        busy: Callable[[int], bool] = lambda user_id: False,
        on_change: Changed = nothing_changed,
        adopt: Callable[[discord.Interaction], None] = adopt_nothing,
        card: discord.ui.Container | None = None,
        closed: bool = False,
    ) -> None:
        """`adopt(interaction)` runs on every click, before anything changes:
        the cog then updates the clicked panel too (one posted before a
        restart is otherwise forgotten)."""
        super().__init__()
        self.service, self.busy, self.on_change = service, busy, on_change
        self.adopt, self.card, self.closed = adopt, card, closed
        self.redraw()

    def draw(self) -> None:
        if self.card is not None:
            self.add_item(self.card)
        if self.closed:
            return
        act = partial(partial, self.act)

        primary = discord.ButtonStyle.primary
        self.add_item(
            layout.row(
                layout.button(buy_label(1), act(buy=1), emoji=TICKET,
                              style=primary, custom_id="lottery:buy1"),
                layout.button(buy_label(10), act(buy=10), emoji=TICKET,
                              style=primary, custom_id="lottery:buy10"),
                layout.button(BUY_SOME, self.buy_some, custom_id="lottery:buy"),
            )
        )  # fmt: skip
        self.add_item(
            layout.row(
                layout.button("Use free tickets", self.use_some,
                              emoji=FREE, style=discord.ButtonStyle.success,
                              custom_id="lottery:free"),
                layout.button("My tickets", act(), emoji="🎯",
                              custom_id="lottery:mine"),
            )
        )  # fmt: skip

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
            notice=notice,
        )
        await panel.open(interaction, ephemeral=True)
        if notice and notice.succeeded:
            await self.on_change()

    async def buy_some(self, interaction: discord.Interaction) -> None:
        async def bought(modal_interaction, count: int) -> None:
            await self.act(modal_interaction, buy=max(count, 0) or -1)

        status = await self.service.status(interaction.user.id)
        await interaction.response.send_modal(TicketModal(bought, status))

    async def use_some(self, interaction: discord.Interaction) -> None:
        """Use free tickets: a form asks how many, when there's a choice."""
        await self.service.catch_up_daily_ticket(interaction.user.id)
        status = await self.service.status(interaction.user.id)
        if free_left(status) < 2:  # none, or only one: no choice to make
            await self.act(interaction, free=rules.MAX_FREE_PER_DRAW)
            return

        async def chosen(modal_interaction, count: int) -> None:
            await self.act(modal_interaction, free=count)

        await interaction.response.send_modal(FreeTicketModal(chosen, status))
