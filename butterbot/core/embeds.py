"""The bot's shared embed style: colours, icons, number formats and builders.

Every feature builds its embeds from these so they look the same: one colour
per meaning, the user as the author, a timestamp, and money always formatted
the same way.
"""

import math
from datetime import datetime, timedelta

import discord

from butterbot.core.clock import utcnow


class Color:
    SUCCESS = discord.Color.from_rgb(67, 181, 129)  # done, won
    FAILURE = discord.Color.from_rgb(240, 71, 71)  # refused, lost
    INFO = discord.Color.from_rgb(88, 101, 242)  # information
    WARNING = discord.Color.from_rgb(250, 166, 26)  # waiting, cooldown, careful
    NEUTRAL = discord.Color.from_rgb(79, 84, 92)


class Icon:
    WALLET = "💰"
    BANK = "🏦"
    NET_WORTH = "💎"
    XP = "✨"
    LEVEL = "⭐"
    STREAK = "🔥"
    TIME = "⏳"
    WIN = "🏆"
    LOSS = "💸"
    TOOL = "🛠️"
    DICE = "🎲"
    SLOTS = "🎰"
    CARDS = "🃏"
    HEIST = "🦹"
    STEAL = "🕵️"
    SUCCESS = "✅"
    FAILURE = "❌"
    WARNING = "⚠️"
    INFO = "ℹ️"
    GIFT = "🎁"
    SHOP = "🛒"
    STATS = "📊"
    MEDALS = ("🥇", "🥈", "🥉")


def place_label(place: int) -> str:
    """🥇 🥈 🥉 for the top three places, then a number."""
    return Icon.MEDALS[place - 1] if place <= len(Icon.MEDALS) else f"`{place:>2}.`"


BLANK = "​"
FILLED, EMPTY = "▰", "▱"


# ---------------- Formatting ----------------


def money(n: int) -> str:
    """An exact amount: $1,234,567."""
    return f"-${-n:,}" if n < 0 else f"${n:,}"


def compact(n: int | float) -> str:
    """1234 -> 1.2K, 1500000 -> 1.5M. Rounds down, so it never overstates."""
    for size, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if n >= size:
            value = math.floor(n / size * 10) / 10
            return f"{value:.1f}".rstrip("0").rstrip(".") + suffix
    return str(n)


def money_short(n: int) -> str:
    """A compact amount for tight spaces: $1.2M."""
    return f"-${compact(-n)}" if n < 0 else f"${compact(n)}"


def signed(n: int) -> str:
    """A change in money: +$500, −$500 or ±$0."""
    if n > 0:
        return f"+${n:,}"
    if n < 0:
        return f"−${-n:,}"
    return "±$0"


def signed_short(n: int) -> str:
    """A compact change in money for a table: +$1.2K, -$300, $0 (a plain
    minus, so table columns stay lined up)."""
    if n > 0:
        return f"+${compact(n)}"
    if n < 0:
        return f"-${compact(-n)}"
    return "$0"


def plural(n: int, word: str, many: str | None = None) -> str:
    """'1 ticket', '3 tickets', '1,200 tickets'; `many` for an odd plural."""
    return f"{n:,} {word if n == 1 else many or word + 's'}"


def record(wins: int, losses: int, draws: int = 0) -> str:
    """'5W-3L', or '5W-3L-1D' when there are draws: every win/loss record."""
    return f"{wins:,}W-{losses:,}L" + (f"-{draws:,}D" if draws else "")


def progress_bar(current: int | float, total: int | float, width: int = 10) -> str:
    """▰▰▰▰▱▱▱▱▱▱ 40%. Clamped to 0–100%; an empty total counts as full."""
    ratio = 1.0 if total <= 0 else max(0.0, min(1.0, current / total))
    filled = round(ratio * width)
    return f"{FILLED * filled}{EMPTY * (width - filled)} {int(ratio * 100)}%"


def pill(text: str) -> str:
    """A value in a grey box (`Diamond 1`), so a number stands out from its
    label. Custom emojis, bold and timestamps don't show inside one."""
    return f"`{text.replace('`', "'")}`"


ANSI = {"green": 32, "red": 31, "yellow": 33, "blue": 34, "grey": 30}
# The widest a table row may be: Discord wraps a longer code-block line instead
# of scrolling it, which breaks the columns. A thread panel fits about 30
# characters, a phone about 25-30.
TABLE_WIDTH = 30


def _columns(rows: list[list[str]], right: set[int], gap: int) -> list[str]:
    """Rows as lined-up text, columns in `right` on the right, `gap` spaces
    apart; one space when two would make a row wider than TABLE_WIDTH."""
    widths = [max(len(r[i]) for r in rows if i < len(r)) for i in range(len(rows[0]))]

    def line(row: list[str], gap: int) -> str:
        cells = [
            cell.rjust(widths[i]) if i in right else cell.ljust(widths[i])
            for i, cell in enumerate(row)
        ]
        return (" " * gap).join(cells).rstrip()

    lines = [line(r, gap) for r in rows]
    if gap > 1 and max(map(len, lines)) > TABLE_WIDTH:  # one space fits more
        lines = [line(r, 1) for r in rows]
    return lines


def table(
    rows: list[list[str]],
    right: set[int] = frozenset(),
    colors: list[str | None] | None = None,
    gap: int = 2,
) -> str:
    """Rows in lined-up columns in a code block (columns in `right` lined up
    on the right, for numbers), `gap` spaces apart. `colors` gives each row a
    colour ("green", "red"...), or None: Discord shows them on desktop; phones
    may show the table in one colour, so a colour never carries meaning
    alone. Custom emojis, bold and timestamps don't show inside a table.
    A row wider than TABLE_WIDTH closes the gap to one space; keep rows
    within it even then."""
    lines = _columns(rows, right, gap)
    if not colors or not any(colors):
        return "```\n" + "\n".join(lines) + "\n```"
    lines = [
        f"\u001b[{ANSI[c]}m{text}\u001b[0m" if c else text
        for text, c in zip(lines, colors + [None] * len(lines))
    ]
    return "```ansi\n" + "\n".join(lines) + "\n```"


# Rank words cut short for a leaderboard row's box ("Ascendant 2" -> "Asc 2"),
# so the box stays narrow and the full name fits after it on a phone.
SHORT_RANK_WORDS = {
    "Platinum": "Plat", "Emerald": "Emer", "Diamond": "Dia", "Ascendant": "Asc",
    "Immortal": "Imm", "Grandmaster": "GM", "Challenger": "Chall",
}  # fmt: skip


def short_rank(rank: str) -> str:
    """'Ascendant 2' -> 'Asc 2', 'Platinum II' -> 'Plat II'; others as they are."""
    return " ".join(SHORT_RANK_WORDS.get(word, word) for word in rank.split())


def player_name(name: str) -> str:
    """A player's full name#tag as plain text behind a row's box (never cut:
    plain text isn't fixed-width, so it fits where a box couldn't)."""
    return discord.utils.escape_markdown(name)


def board_rows(
    rows: list[tuple[int, str, str, str]], icons: list[str], score: str
) -> str:
    """Leaderboard rows after each player's rank icon: place, short rank and
    score lined up in a box (icon_rows), then the full name#tag. No medals:
    the place is already in the box."""
    return icon_rows(
        [["#", "Rank", score]]
        + [[str(place), short_rank(rank), value] for place, _, rank, value in rows],
        ["🏆", *icons],
        right={0, 2},
        after=["Player"] + [player_name(name) for _, name, *_ in rows],
    )


MISSING_ICON = "❔"  # an icon not loaded yet: something as wide, so rows line up


def icon_rows(
    rows: list[list[str]],
    icons: list[str],
    right: set[int] = frozenset(),
    after: list[str] | None = None,
    limit: int = 1000,
) -> str:
    """A table whose rows each start with an icon (an agent's face), which a
    code block can't show: each row is its own grey box (like a pill) after
    its icon, columns lined up because the boxes are monospace. The first row
    is the header and its icon (a plain emoji) stands over the column of
    icons. `after` goes behind a row's box (π). No colours, and rows past
    `limit` characters become "+3 more"."""
    lines = []
    for i, (icon, text) in enumerate(zip(icons, _columns(rows, right, 2))):
        line = f"{icon or MISSING_ICON} {pill(text)}"
        if after and i < len(after) and after[i]:
            line += f" {after[i]}"
        lines.append(line)
    shown, total = [], 0
    for i, line in enumerate(lines):
        if total + len(line) > limit - 20:  # room for "+N more"
            shown.append(f"-# +{len(lines) - i} more")
            break
        shown.append(line)
        total += len(line) + 1
    return "\n".join(shown)


def clip(text: str, limit: int = 1024) -> str:
    """Fit text in an embed field (1024 characters) or another limit."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def relative(when: datetime) -> str:
    """A Discord timestamp that reads 'in 3 hours' in each user's own time."""
    return discord.utils.format_dt(when, style="R")


def clock(when: datetime) -> str:
    """A Discord timestamp that shows the time of day, e.g. 7:00 PM."""
    return discord.utils.format_dt(when, style="t")


def full(moment: datetime) -> str:
    """A Discord timestamp with the date and time, e.g. December 10, 2026 7:00 PM."""
    return discord.utils.format_dt(moment, style="f")


def date(moment: datetime) -> str:
    """A Discord timestamp that shows the day, e.g. December 10, 2026."""
    return discord.utils.format_dt(moment, style="D")


def when(moment: datetime, now: datetime | None = None) -> str:
    """'in 5 hours (7:00 PM)', with the date as well when it's over a day away.

    Discord shows it in each reader's own time zone. It doesn't render in embed
    titles, footers, field names or menu options: use plain text there.
    """
    now = now or utcnow()
    exact = clock if moment - now <= timedelta(days=1) else full
    return f"{relative(moment)} ({exact(moment)})"


def next_midnight(now: datetime | None = None) -> datetime:
    """The next midnight UTC, when the daily, interest and lottery reset."""
    now = now or utcnow()
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def nightly(now: datetime | None = None) -> str:
    """'every night at 7:00 PM', midnight UTC in the reader's own time."""
    return f"every night at {clock(next_midnight(now))}"


# ---------------- Builders ----------------


def make(
    title: str | None = None,
    *,
    description: str | None = None,
    color: discord.Color = Color.INFO,
    user: discord.abc.User | None = None,
    footer: str | None = None,
    url: str | None = None,
    timestamp: datetime | None = None,
    stamped: bool = True,
) -> discord.Embed:
    """An embed in the bot's style: optional user as author, timestamped
    unless `stamped=False` (a command's reply: Discord already shows who
    used it and when)."""
    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        url=url,
        timestamp=(timestamp or utcnow()) if stamped else None,
    )
    if user is not None:
        avatar = getattr(user, "display_avatar", None)
        embed.set_author(
            name=user.display_name, icon_url=avatar.url if avatar else None
        )
    if footer:
        embed.set_footer(text=footer)
    return embed


def success(title: str, **kwargs) -> discord.Embed:
    return make(f"{Icon.SUCCESS} {title}", color=Color.SUCCESS, **kwargs)


def failure(title: str, **kwargs) -> discord.Embed:
    return make(f"{Icon.FAILURE} {title}", color=Color.FAILURE, **kwargs)


def warning(title: str, **kwargs) -> discord.Embed:
    return make(f"{Icon.WARNING} {title}", color=Color.WARNING, **kwargs)


def info(title: str, **kwargs) -> discord.Embed:
    return make(title, color=Color.INFO, **kwargs)


def error_embed(message: str, title: str | None = None) -> discord.Embed:
    """A refusal shown to the user, e.g. not enough money. Send it with
    replies.refuse()."""
    message = message.removeprefix("❌").strip()
    return make(
        f"{Icon.FAILURE} {title or "Can't do that"}",
        description=message,
        color=Color.FAILURE,
    )


def wallet_line(wallet: int, before: int | None = None) -> str:
    line = f"**{money(wallet)}**"
    if before is not None and before != wallet:
        line += f" ({signed(wallet - before)})"
    return line


def bank_line(balance: int, cap: int | None = None, before: int | None = None) -> str:
    line = f"**{money(balance)}**"
    if cap:
        line += f" / {money(cap)}"
    if before is not None and before != balance:
        line += f" ({signed(balance - before)})"
    return line


def fact(label: str, value: str) -> str:
    """One fact on one line: "💰 Wallet • **$1,200**" (never the label on
    one line and its value on the next: twice as tall on a phone)."""
    return f"{label} • {value}"


def add_lines(embed: discord.Embed, *lines: str) -> discord.Embed:
    """Lines added under the description (a result's facts), skipping empty
    ones."""
    text = "\n".join(line for line in lines if line)
    if text:
        embed.description = (
            f"{embed.description}\n{text}" if embed.description else text
        )
    return embed


def add_part(embed: discord.Embed, *lines: str) -> discord.Embed:
    """Lines starting a new part of a one-off reply, after a blank line:
    an embed has no dividers, so this is where a card would put one."""
    text = "\n".join(line for line in lines if line)
    if text and embed.description:
        embed.description += "\n"
    return add_lines(embed, text)


def add_balance(
    embed: discord.Embed,
    *,
    wallet: int,
    before: int | None = None,
    bank: int | None = None,
    bank_cap: int | None = None,
    bank_before: int | None = None,
) -> discord.Embed:
    """The money lines every economy result ends with."""
    return add_lines(
        embed,
        fact(f"{Icon.WALLET} Wallet", wallet_line(wallet, before)),
        fact(f"{Icon.BANK} Bank", bank_line(bank, bank_cap, bank_before))
        if bank is not None
        else "",
    )
