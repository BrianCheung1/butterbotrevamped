"""The lottery's embeds: the panel, the draw announcement and the /daily line."""

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Icon, money
from butterbot.features.lottery import rules
from butterbot.features.lottery.repository import Draw
from butterbot.features.lottery.service import DrawResult, LotteryStatus

TICKET = "🎟️"
JACKPOT = "💎"


def how_it_works() -> str:
    return (
        f"Tickets cost **{money(rules.TICKET_PRICE)}**, and `/daily` gives you one "
        "free. At midnight UTC one ticket wins the **prize**: "
        f"{100 - rules.HOUSE_CUT_PERCENT}% of the ticket money, plus "
        f"**{money(rules.BONUS_PER_BUYER)} from the bot for each player who buys** "
        f"once {rules.BONUS_MIN_BUYERS} or more do (up to {money(rules.BONUS_MAX)}). "
        "The winner also has a "
        f"**1 in {rules.JACKPOT_ODDS}** chance at the {JACKPOT} jackpot. If no one "
        f"hits it, it grows by {money(rules.JACKPOT_GROWTH)}.\n"
        f"-# More tickets, better odds. Buy up to {rules.MAX_TICKETS} a day. "
        "Free tickets can win but don't add to the prize."
    )


def tickets_text(entry) -> str:
    free = f" ({entry.free} free)" if entry.free else ""
    return f"**{entry.tickets}** ticket(s){free}"


def prize_text(status: LotteryStatus) -> str:
    """Tonight's prize, and how the next buyer would raise it."""
    text = f"**{money(status.prize)}**"
    if status.buyers < rules.BONUS_MIN_BUYERS:
        start = money(rules.bonus(rules.BONUS_MIN_BUYERS))
        text += f"\n-# The bot adds {start} once {rules.BONUS_MIN_BUYERS} players buy"
    elif rules.bonus(status.buyers + 1) > rules.bonus(status.buyers):
        text += f"\n-# +{money(rules.BONUS_PER_BUYER)} for each new player who buys"
    return text


def last_draw_text(last: Draw) -> str:
    if last.total == 0:
        return "No prize: nobody bought tickets, and the jackpot wasn't hit."
    jackpot = f" + {JACKPOT} {money(last.jackpot)}" if last.jackpot else ""
    return f"<@{last.winner_id}> won **{money(last.prize)}**{jackpot}"


def lottery_embed(
    user: discord.abc.User, status: LotteryStatus, notice: str | None = None
) -> discord.Embed:
    lines = [notice, ""] if notice else []
    lines.append(how_it_works())
    embed = embeds.info(
        f"{TICKET} Daily lottery", description="\n".join(lines), user=user
    )
    embed.add_field(name=f"{Icon.WIN} Tonight's prize", value=prize_text(status))
    embed.add_field(
        name=f"{JACKPOT} Jackpot",
        value=f"**{money(status.jackpot)}**\n-# 1 in {rules.JACKPOT_ODDS} chance",
    )
    embed.add_field(name=f"{Icon.TIME} Draw", value=embeds.relative(status.draws_at))
    embed.add_field(
        name=f"{TICKET} Tickets",
        value=(
            f"{status.tickets:,} from {status.players} player(s)\n"
            f"-# {status.buyers} player(s) bought tickets"
        ),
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
        embed.add_field(
            name="🗓️ Last draw", value=last_draw_text(status.last), inline=False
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
        embed = embeds.success(title, description=won)
    elif draw.prize:
        embed = embeds.success(
            f"{TICKET} Lottery winner",
            description=f"<@{draw.winner_id}> won **{money(draw.prize)}**!",
        )
    else:
        embed = embeds.info(
            f"{TICKET} No lottery winner tonight",
            description=(
                "Nobody bought tickets, so there was no prize, and the jackpot "
                "wasn't hit."
            ),
        )
    embed.add_field(
        name=f"{TICKET} Tickets",
        value=f"{draw.tickets:,} from {draw.players} player(s)",
    )
    if result.top and draw.prize:
        embed.add_field(
            name="🎯 Most tickets",
            value="\n".join(f"<@{e.user_id}> • {e.tickets}" for e in result.top),
        )
    jackpot_note = "" if draw.jackpot else " (nobody hit it, so it grew)"
    embed.add_field(
        name="Tonight's draw",
        value=(
            f"{JACKPOT} Jackpot **{money(result.jackpot_now)}**{jackpot_note}\n"
            f"Once {rules.BONUS_MIN_BUYERS}+ players buy, each adds "
            f"{money(rules.BONUS_PER_BUYER)} to the prize.\n"
            "-# Claim `/daily` for a free ticket, or buy more with `/lottery`"
        ),
        inline=False,
    )
    return embed


def daily_line(status: LotteryStatus) -> str:
    """For the /daily card: the free ticket, and what tonight's draw is worth."""
    return (
        f"{TICKET} Free ticket added for tonight's draw • Prize "
        f"**{money(status.prize)}** • {JACKPOT} Jackpot **{money(status.jackpot)}**\n"
        f"-# Buy tickets with `/lottery`: once {rules.BONUS_MIN_BUYERS}+ players "
        f"buy, each adds {money(rules.BONUS_PER_BUYER)} to the prize"
    )
