"""The lottery's embeds: the panel, the draw announcement and the /daily line."""

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Icon, money
from butterbot.features.lottery import rules
from butterbot.features.lottery.service import DrawResult, LotteryStatus

TICKET = "🎟️"
JACKPOT = "💎"


def how_it_works() -> str:
    return (
        f"Tickets cost **{money(rules.TICKET_PRICE)}**, and `/daily` gives you one "
        "free. At midnight UTC one ticket wins the **prize**: "
        f"{money(rules.BONUS_PRIZE)} from the bot plus "
        f"{100 - rules.HOUSE_CUT_PERCENT}% of the ticket money. The winner also "
        f"has a **1 in {rules.JACKPOT_ODDS}** chance at the {JACKPOT} jackpot. "
        f"If no one hits it, it grows by {money(rules.JACKPOT_GROWTH)}.\n"
        f"-# More tickets, better odds. Buy up to {rules.MAX_TICKETS} a day."
    )


def tickets_text(entry) -> str:
    free = f" ({entry.free} free)" if entry.free else ""
    return f"**{entry.tickets}** ticket(s){free}"


def lottery_embed(
    user: discord.abc.User, status: LotteryStatus, notice: str | None = None
) -> discord.Embed:
    lines = [notice, ""] if notice else []
    lines.append(how_it_works())
    embed = embeds.info(
        f"{TICKET} Daily lottery", description="\n".join(lines), user=user
    )
    embed.add_field(
        name=f"{Icon.WIN} Tonight's prize", value=f"**{money(status.prize)}**"
    )
    embed.add_field(
        name=f"{JACKPOT} Jackpot",
        value=f"**{money(status.jackpot)}**\n-# 1 in {rules.JACKPOT_ODDS} chance",
    )
    embed.add_field(name=f"{Icon.TIME} Draw", value=embeds.relative(status.draws_at))
    embed.add_field(
        name=f"{TICKET} Tickets",
        value=f"{status.tickets:,} from {status.players} player(s)",
    )
    mine = status.mine
    embed.add_field(
        name="🎯 Yours",
        value=(
            f"{tickets_text(mine)} • {status.chance:.1%} chance to win"
            if mine.tickets
            else "None yet. Claim `/daily` for a free one!"
        ),
    )
    if status.last:
        last = status.last
        jackpot = f" + {JACKPOT} {money(last.jackpot)}" if last.jackpot else ""
        embed.add_field(
            name="🗓️ Last draw",
            value=f"<@{last.winner_id}> won **{money(last.prize)}**{jackpot}",
            inline=False,
        )
    embed.set_footer(text=f"Wallet {money(status.wallet)}")
    return embed


def draw_embed(result: DrawResult) -> discord.Embed:
    draw = result.draw
    if draw.jackpot:
        title = f"{JACKPOT} JACKPOT! Lottery winner"
        won = (
            f"<@{draw.winner_id}> won **{money(draw.total)}**: the "
            f"{money(draw.prize)} prize **and** the {money(draw.jackpot)} jackpot!"
        )
    else:
        title = f"{TICKET} Lottery winner"
        won = f"<@{draw.winner_id}> won **{money(draw.prize)}**!"
    embed = embeds.success(title, description=won)
    embed.add_field(
        name=f"{TICKET} Tickets",
        value=f"{draw.tickets:,} from {draw.players} player(s)",
    )
    if result.top:
        embed.add_field(
            name="🎯 Most tickets",
            value="\n".join(f"<@{e.user_id}> • {e.tickets}" for e in result.top),
        )
    jackpot_note = "" if draw.jackpot else " (nobody hit it, so it grew)"
    embed.add_field(
        name="Tonight's draw",
        value=(
            f"Prize from **{money(rules.BONUS_PRIZE)}** • {JACKPOT} jackpot "
            f"**{money(result.jackpot_now)}**{jackpot_note}\n"
            "-# Claim `/daily` for a free ticket, or buy more with `/lottery`"
        ),
        inline=False,
    )
    return embed


def daily_line(status: LotteryStatus) -> str:
    """For the /daily card: the free ticket, and what tonight's draw is worth."""
    return (
        f"{TICKET} Free lottery ticket added • Tonight's prize "
        f"**{money(status.prize)}** • {JACKPOT} Jackpot **{money(status.jackpot)}**\n"
        "-# Buy more with `/lottery`"
    )
