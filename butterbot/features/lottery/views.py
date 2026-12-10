"""The lottery's embeds: the panel, the draw announcement and the /daily line."""

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color, Icon, money
from butterbot.features.lottery import rules
from butterbot.features.lottery.repository import Activity, Draw
from butterbot.features.lottery.service import DrawResult, LotteryStatus

TICKET = "🎟️"
JACKPOT = "💎"
FREE = "🎫"


def how_it_works() -> str:
    return (
        f"Tickets cost **{money(rules.TICKET_PRICE)}**. At midnight UTC each ticket "
        f"has a **1 in {rules.WIN_ODDS}** chance to hit the {JACKPOT} jackpot. "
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
    user: discord.abc.User, status: LotteryStatus, notice: str | None = None
) -> discord.Embed:
    """A player's private panel: what just happened, their tickets, chance,
    saved free tickets and wallet. The jackpot and the rest are on the public
    panel."""
    if notice and notice.startswith("❌"):
        color = Color.FAILURE
    elif notice and notice.startswith("✅"):
        color = Color.SUCCESS
    else:
        color = Color.INFO
    embed = embeds.make(
        f"{TICKET} Your lottery tickets", description=notice, color=color, user=user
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
            f"{JACKPOT} jackpot at midnight UTC. Most nights nobody hits and it "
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
