"""/stats pages (embeds, shared with /player; /stats shows them as V2) and
/leaderboard."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import discord

from butterbot.core import embeds, layout
from butterbot.core.clock import from_db_time, utcnow
from butterbot.core.embeds import Icon, money, money_short, signed
from butterbot.core.layout import OwnedLayout
from butterbot.core.pagination import (
    LastingChoice,
    clamp,
    lasting_nav,
    page_buttons,
    page_count,
)
from butterbot.core.views import UNTIL_RESTART, tab_button
from butterbot.features.economy import titles
from butterbot.features.economy.rules import INTEREST_RATE
from butterbot.features.gambling.rules import daily_nets
from butterbot.features.gambling.views import streak_text
from butterbot.features.work.rules import (
    level_progress,
    next_level_xp,
    tool_bonus,
    tool_display_name,
)

GAMES = [
    (Icon.DICE, "Rolls", "rolls"),
    (Icon.CARDS, "Blackjack", "blackjacks"),
    (Icon.SLOTS, "Slots", "slots"),
]
WORK = [
    ("⛏️", "Mining", "mining", "pickaxe"),
    ("🎣", "Fishing", "fishing", "fishingrod"),
]
LEADERBOARD_TITLES = {
    "balance": f"{Icon.WALLET} Richest wallets",
    "bank_balance": f"{Icon.BANK} Biggest banks",
    "mining_level": "⛏️ Top miners",
    "fishing_level": "🎣 Top fishers",
    "gambling_profit": f"{Icon.DICE} Best gamblers",
    "biggest_win": f"{Icon.WIN} Biggest wins",
    "best_win_streak": f"{Icon.STREAK} Longest win streaks",
    "lottery_winnings": "🎟️ Lottery winners",
}


def game_stats_embed(user: discord.abc.User, stats: dict) -> discord.Embed:
    embed = embeds.info(f"{Icon.STATS} Game stats", user=user)
    total_net = 0
    for icon, name, key in GAMES:
        won, lost = stats.get(f"{key}_won", 0), stats.get(f"{key}_lost", 0)
        played = stats.get(f"{key}_played", 0)
        winnings = stats.get(f"{key}_total_won", 0)
        losses = stats.get(f"{key}_total_lost", 0)
        net = winnings - losses
        total_net += net
        rate = f"{won / played:.0%}" if played else "–"
        embed.add_field(
            name=f"{icon} {name}",
            value=(
                f"**{played:,}** played • {embeds.record(won, lost)} • {rate} won\n"
                f"Won {money_short(winnings)} • Lost {money_short(losses)} • "
                f"Net **{signed(net)}**"
            ),
            inline=False,
        )
    embed.set_footer(
        text=f"Games net: {signed(total_net)} • Gambling profit on /leaderboard "
        "also counts heists and the lottery"
    )
    if not any(stats.get(f"{key}_played", 0) for _, _, key in GAMES):
        embed.description = NEW_PLAYER
    return embed


NEW_PLAYER = (
    "No games played yet. **New here?**\n"
    "-# 💡 Claim /daily, earn with /mine or /fish, keep it safe in /bank, "
    "then try /roll, /slots or /blackjack."
)


def work_stats_embed(
    user: discord.abc.User, stats: dict, equipped: dict
) -> discord.Embed:
    embed = embeds.info(f"{Icon.STATS} Work stats", user=user)
    for emoji, title, key, tool_key in WORK:
        level = stats.get(f"{key}_level", 1)
        xp = stats.get(f"{key}_xp", 0)
        next_xp = next_level_xp(level)
        tool = equipped.get(tool_key)
        tool_text = (
            f"{tool_display_name(tool)} (+{int(tool_bonus(tool) * 100)}%)"
            if tool
            else "None"
        )
        embed.add_field(
            name=f"{emoji} {title} • Level {level}",
            value=(
                f"`{embeds.progress_bar(*level_progress(level, xp))}` "
                f"{xp:,} / {next_xp:,} XP\n"
                f"**{stats.get(f'total_{key}', 0):,}** trips • Earned "
                f"**{money(stats.get(f'total_{key}_value', 0))}**\n"
                f"{Icon.TOOL} {tool_text}"
            ),
            inline=False,
        )
    return embed


def rank_label(i: int) -> str:
    return Icon.MEDALS[i - 1] if i <= len(Icon.MEDALS) else f"`#{i:<2}`"


def board_value(kind: str, row: dict) -> str:
    if kind == "mining_level":
        return f"Level **{row['mining_level']}** • {row['mining_xp']:,} XP"
    if kind == "fishing_level":
        return f"Level **{row['fishing_level']}** • {row['fishing_xp']:,} XP"
    if kind == "balance":
        return f"**{money(row['balance'])}**"
    if kind == "gambling_profit":
        return f"**{signed(row['profit'])}**"
    if kind == "biggest_win":
        game = GAME_NAMES.get(row["biggest_win_game"], "")
        return f"**{signed(row['biggest_win'])}** {game}".rstrip()
    if kind == "lottery_winnings":
        return f"**{money(row['won'])}** • {embeds.plural(row['jackpots'], 'jackpot')}"
    if kind == "best_win_streak":
        return f"**{row['best_win_streak']}** wins in a row"
    return f"**{money(row['bank_balance'])}**"


NOBODY_UP = "Nobody's up yet: everyone has lost more than they've won."


def nobody_up(kind: str, rows: list[dict]) -> bool:
    """The gambling board with no one in profit: its 1st place is a loss."""
    return kind == "gambling_profit" and bool(rows) and rows[0]["profit"] <= 0


def _named(name: str, row: dict) -> str:
    """The name with its title's emoji, if the player shows one."""
    shown = titles.title(row.get("title"))
    return f"{name} {shown.emoji}" if shown else name


def _line(i: int, name: str, kind: str, row: dict) -> str:
    return f"{rank_label(i)} {_named(name, row)} • {board_value(kind, row)}"


OVERVIEW = "overview"
# What each board ranks and how to climb it: shown on the overview and the board.
BOARD_CHOICES = {
    "balance": ("Balance", Icon.WALLET, "Cash in your wallet. Bank money doesn't count."),
    "bank_balance": (
        "Bank balance", Icon.BANK,
        f"Money in /bank, which earns {INTEREST_RATE:.1%} interest a day.",
    ),
    "mining_level": ("Mining level", "⛏️", "Level up with /mine. Ties go to more XP."),
    "fishing_level": ("Fishing level", "🎣", "Level up with /fish. Ties go to more XP."),
    "gambling_profit": (
        "Gambling profit", Icon.DICE,
        "Winnings minus losses across roll, slots, blackjack, heists and the lottery.",
    ),
    "biggest_win": (
        "Biggest win", Icon.WIN, "The most won in a single game or heist.",
    ),
    "best_win_streak": (
        "Longest win streak", Icon.STREAK,
        "Most games won in a row. A tie doesn't break a streak.",
    ),
    "lottery_winnings": (
        "Lottery winnings", "🎟️", "Total won from lottery jackpots. Try /lottery.",
    ),
}  # fmt: skip


def rank_of(rows: list[dict], user_id: int | None) -> int | None:
    """The user's place on a board (shared with anyone on the same score)."""
    return next(
        (r.get("place", i) for i, r in enumerate(rows, 1) if r["user_id"] == user_id),
        None,
    )


PICK = "Choose a leaderboard"
BOARD_KEY = "server_board"  # the daily post's lasting pages


def board_options(kind: str) -> list[discord.SelectOption]:
    """The board menu, with `kind` chosen."""
    choices = [(OVERVIEW, ("Overview", "📋", "Every board's leader"))]
    return [
        discord.SelectOption(
            label=label, value=key, emoji=emoji, description=about[:100],
            default=key == kind,
        )
        for key, (label, emoji, about) in choices + list(BOARD_CHOICES.items())
    ]  # fmt: skip


PER_PAGE = 10


def member_name(guild: discord.Guild | None, user_id: int) -> str:
    member = guild.get_member(user_id) if guild else None
    return member.display_name if member is not None else "*someone who left*"


def overview_leads(
    boards: dict[str, list[dict]], guild, viewer_id: int | None = None
) -> list[tuple[str, str, str]]:
    """(name, what it ranks, its leader) for every board, with the viewer's
    rank if someone is looking."""
    found = []
    for key, (label, emoji, about) in BOARD_CHOICES.items():
        rows = boards.get(key, [])
        if nobody_up(key, rows):
            lead = NOBODY_UP
        elif rows:
            top = rows[0]
            name = _named(member_name(guild, top["user_id"]), top)
            lead = f"{name} {board_value(key, top)}"
        else:
            lead = "No one yet"
        if viewer_id is not None and rows:
            rank = rank_of(rows, viewer_id)
            lead += f" • You: #{rank}" if rank else " • You: not ranked"
        found.append((f"{emoji} **{label}**", about, lead))
    return found


OVERVIEW_TITLE = "🏆 Leaderboards"


def board_body(rows: list[dict], kind: str, page: int, guild) -> str:
    """One page of one board's ranking."""
    start = page * PER_PAGE
    lines = [
        _line(row.get("place", i), member_name(guild, row["user_id"]), kind, row)
        for i, row in enumerate(rows[start : start + PER_PAGE], start=start + 1)
    ]
    body = "\n".join(lines) if lines else "No one yet. Be the first!"
    if nobody_up(kind, rows):
        body = f"**{NOBODY_UP}**\n\n{body}"
    return body


def board_card(
    kind: str,
    boards: dict[str, list[dict]],
    guild,
    page: int,
    menu: discord.ui.ActionRow,
    viewer_id: int | None = None,
) -> tuple[discord.ui.Container, int, int]:
    """The overview or one page of one board, with the board `menu` inside,
    as the nightly post and /leaderboard both show it; the viewer's rank when
    someone is looking. Returns (card, page shown, pages)."""
    updated = f"Updated {embeds.relative(utcnow())}"
    if kind == OVERVIEW:
        # One line a board, so the overview fits on one screen; what each
        # ranks is in the menu and on the board's own page.
        leads = "\n".join(
            f"{name} • {lead}"
            for name, _, lead in overview_leads(boards, guild, viewer_id)
        )
        card = layout.card(
            layout.heading(OVERVIEW_TITLE),
            layout.text(leads),
            menu,
            layout.small(
                f"{updated} • Pick a board for its full ranking and how to climb it"
            ),
        )
        return card, 0, 1
    rows = boards[kind]
    pages = page_count(len(rows), PER_PAGE)
    page = clamp(page, pages)
    footer = [embeds.plural(len(rows), "player")]
    if pages > 1:
        footer.insert(0, f"Page {page + 1}/{pages}")
    if viewer_id is not None:
        rank = rank_of(rows, viewer_id)
        footer.append(f"Your rank: #{rank}" if rank else "You're not ranked")
    footer.append(updated)
    card = layout.card(
        layout.heading(LEADERBOARD_TITLES.get(kind, "Leaderboard")),
        layout.small(BOARD_CHOICES[kind][2]),
        layout.text(board_body(rows, kind, page, guild)),
        menu,
        layout.small(" • ".join(footer)),
    )
    return card, page, pages


def lasting_board(
    kind: str, boards: dict[str, list[dict]], guild, page: int
) -> layout.Post:
    """The nightly post's page: its menu and pages work for anyone, for good,
    and each click draws the boards as they are then."""
    menu = layout.row(LastingChoice(BOARD_KEY, board_options(kind), PICK))
    card, page, pages = board_card(kind, boards, guild, page, menu)
    return layout.Post(card, *lasting_nav(BOARD_KEY, kind, page, pages))


class LeaderboardScreen(OwnedLayout):
    """/leaderboard: the nightly post's cards for the person who asked, with
    their rank: an overview of every board, or one board in pages, and a
    menu to switch.

    `boards` holds the rows loaded so far, by board key."""

    def __init__(
        self,
        boards: dict[str, list[dict]],
        kind: str,
        guild: discord.Guild | None,
        load: Callable[[str], Awaitable[list[dict]]],
        interaction: discord.Interaction,
    ) -> None:
        super().__init__(
            interaction.user.id,
            hint="Run `/leaderboard` to get your own.",
            timeout=UNTIL_RESTART,
            origin=interaction,
        )
        self.boards, self.kind, self.guild, self.load = boards, kind, guild, load
        self.viewer_id = interaction.user.id
        self.page = 0

    def draw(self) -> None:
        menu = discord.ui.Select(placeholder=PICK, options=board_options(self.kind))
        menu.callback = self._switch
        card, self.page, pages = board_card(
            self.kind, self.boards, self.guild, self.page, layout.row(menu),
            self.viewer_id,
        )  # fmt: skip
        self.add_item(card)
        if pages > 1:
            self.add_item(layout.row(*page_buttons(self.page, pages, self._turn)))

    async def _turn(self, interaction: discord.Interaction, page: int) -> None:
        self.page = page
        await self.show(interaction)

    async def _switch(self, interaction: discord.Interaction) -> None:
        kind = interaction.data["values"][0]
        # Loaded first: a click meanwhile still draws the board that's there.
        if kind == OVERVIEW:
            self.boards = await load_all(self.load)
        else:
            self.boards = self.boards | {kind: await self.load(kind)}
        self.kind, self.page = kind, 0
        await self.show(interaction)


async def load_all(
    load: Callable[[str], Awaitable[list[dict]]],
) -> dict[str, list[dict]]:
    return {key: await load(key) for key in BOARD_CHOICES}


# ---------------- Records, and heists and steals ----------------

GAME_NAMES = {
    "roll": f"{Icon.DICE} Roll",
    "slots": f"{Icon.SLOTS} Slots",
    "blackjack": f"{Icon.CARDS} Blackjack",
    "heist": f"{Icon.HEIST} Heist",
}
SPARKS = "▁▂▃▄▅▆▇█"


def sparkline(values: list[int]) -> str:
    """▁▃▅▇ from low to high; a flat line when every value is the same."""
    lo, hi = min(values), max(values)
    if hi == lo:
        return SPARKS[0] * len(values)
    top = len(SPARKS) - 1
    return "".join(SPARKS[round((v - lo) / (hi - lo) * top)] for v in values)


def _when(stamp: str | None) -> str:
    when = from_db_time(stamp)
    return f" • {embeds.relative(when)}" if when else ""


def favourite_game(game_stats: dict, heist_stats: dict) -> tuple[str, float] | None:
    """The most played game and its share of all games, or None if none played."""
    counts = {
        "roll": game_stats.get("rolls_played", 0),
        "slots": game_stats.get("slots_played", 0),
        "blackjack": game_stats.get("blackjacks_played", 0),
        "heist": heist_stats.get("heists_joined", 0),
    }
    total = sum(counts.values())
    if total == 0:
        return None
    game = max(counts, key=counts.get)
    return game, counts[game] / total


def records_embed(
    user: discord.abc.User,
    records: dict,
    game_stats: dict,
    heist_stats: dict,
    now: datetime | None = None,
) -> discord.Embed:
    since = from_db_time(records.get("since"))
    embed = embeds.info(
        f"{Icon.WIN} Records",
        user=user,
        description=f"-# Since {embeds.date(since)}" if since else None,
        footer="Roll, slots, blackjack and heists",
    )
    if not records.get("games"):
        embed.description = "No games played since records started. Go play one!"
        return embed
    win, loss = records.get("biggest_win", 0), records.get("biggest_loss", 0)
    embed.add_field(
        name="Biggest win",
        value=(
            f"**{signed(win)}** {GAME_NAMES.get(records.get('biggest_win_game'), '')}"
            f"{_when(records.get('biggest_win_at'))}"
            if win
            else "–"
        ),
        inline=False,
    )
    embed.add_field(
        name="Biggest loss",
        value=(
            f"**{signed(-loss)}** {GAME_NAMES.get(records.get('biggest_loss_game'), '')}"
            f"{_when(records.get('biggest_loss_at'))}"
            if loss
            else "–"
        ),
        inline=False,
    )
    current = streak_text(records.get("streak", 0))
    embed.add_field(
        name=f"{Icon.STREAK} Streaks",
        value=f"Best **{embeds.plural(records.get('best_win_streak', 0), 'win')}** • "
        f"Worst **{embeds.plural(records.get('worst_loss_streak', 0), 'loss', 'losses')}**"
        + (f"\nNow: {current}" if current else ""),
        inline=False,
    )
    played = (
        f"Wagered **{money_short(records.get('wagered', 0))}** over "
        f"{embeds.plural(records.get('games', 0), 'game')}"
    )
    if fav := favourite_game(game_stats, heist_stats):
        played += f"\nFavourite: {GAME_NAMES[fav[0]]} ({fav[1]:.0%} of games)"
    nets = daily_nets(records.get("recent", []), now or utcnow())
    running, total = [], 0
    for net in nets:
        total += net
        running.append(total)
    played += f"\nLast {len(nets)} days: **{signed(total)}** `{sparkline(running)}`"
    embed.add_field(name=f"{Icon.DICE} Play", value=played, inline=False)
    return embed


def heist_steal_embed(
    user: discord.abc.User, heist: dict, steal: dict
) -> discord.Embed:
    embed = embeds.info(f"{Icon.HEIST} Heists & steals", user=user)
    joined, won = heist.get("heists_joined", 0), heist.get("heists_won", 0)
    gained, lost = heist.get("total_loot_gained", 0), heist.get("total_loot_lost", 0)
    rate = f" ({won / joined:.0%})" if joined else ""
    embed.add_field(
        name=f"{Icon.HEIST} Heists",
        value=(
            f"**{joined:,}** joined • {won:,} won{rate}\n"
            f"Gained {money_short(gained)} • Lost {money_short(lost)}\n"
            f"Net **{signed(gained - lost)}**"
        ),
        inline=False,
    )
    tried, worked = steal.get("steals_attempted", 0), steal.get("steals_successful", 0)
    rate = f" ({worked / tried:.0%})" if tried else ""
    robbed = steal.get("times_stolen_from", 0)
    last = from_db_time(steal.get("last_stolen_from_at"))
    embed.add_field(
        name=f"{Icon.STEAL} Steals",
        value=(
            f"**{tried:,}** tried • {worked:,} worked{rate}\n"
            f"Stole {money_short(steal.get('total_amount_stolen', 0))} • "
            f"Lost {money_short(steal.get('amount_lost_to_failed_steals', 0))} "
            "on failed tries\n"
            f"Robbed **{robbed:,}** times for "
            f"{money_short(steal.get('amount_stolen_by_others', 0))}"
            + (f" • last {embeds.relative(last)}" if last else "")
            + "\nCaught thieves for "
            f"{money_short(steal.get('amount_gained_from_failed_steals', 0))}"
        ),
        inline=False,
    )
    return embed


def lottery_stats_embed(user: discord.abc.User, stats: dict) -> discord.Embed:
    embed = embeds.info("🎟️ Lottery", user=user)
    if not stats.get("draws_entered"):
        embed.description = "No lottery tickets yet. Try `/lottery`!"
        return embed
    bought, free = stats["tickets_bought"], stats["free_tickets_used"]
    embed.add_field(
        name="🎟️ Tickets",
        value=(
            f"**{bought:,}** bought • {free:,} free\n"
            f"In {embeds.plural(stats['draws_entered'], 'draw')}"
        ),
        inline=False,
    )
    jackpots = stats["jackpots_won"]
    last = stats.get("last_win_date")
    if last:  # a draw's date: it's drawn at the next midnight UTC
        last = embeds.date(
            datetime.fromisoformat(last).replace(tzinfo=UTC) + timedelta(days=1)
        )
    embed.add_field(
        name="💎 Jackpots",
        value=(
            f"**{jackpots}** won\nBiggest {money(stats['biggest_win'])}"
            + (f"\nLast on {last}" if last else "")
            if jackpots
            else "None yet"
        ),
        inline=False,
    )
    won, spent = stats["total_won"], stats["spent"]
    embed.add_field(
        name="💰 Money",
        value=f"Won {money(won)} • Spent {money(spent)}\nNet **{signed(won - spent)}**",
        inline=False,
    )
    return embed


# ---------------- The /stats message ----------------

STATS_TABS = {
    "game": ("Games", Icon.DICE),
    "records": ("Records", Icon.WIN),
    "heist": ("Heists & steals", Icon.HEIST),
    "lottery": ("Lottery", "🎟️"),
    "work": ("Work", "⛏️"),
}


class StatsScreen(OwnedLayout):
    """/stats (V2): one page in a card, with whose stats they are and their
    avatar at the top, and a tab per page under it."""

    def __init__(
        self,
        owner_id: int,
        user: discord.abc.User,
        show: str,
        build: Callable[[str], Awaitable[discord.Embed]],
    ) -> None:
        super().__init__(
            owner_id, hint="Run `/stats` to look for yourself.", timeout=UNTIL_RESTART
        )
        self.user, self.tab, self.build = user, show, build
        self.page: discord.Embed | None = None

    async def load(self, tab: str | None = None) -> None:
        """Build a tab's page (the open one before the first draw), then open
        it: tab and page change together, so a slow page can't end up under
        another tab."""
        tab = tab or self.tab
        page = await self.build(tab)
        page.title = f"{page.title} • {self.user.display_name}"
        page.set_thumbnail(url=self.user.display_avatar.url)
        self.tab, self.page = tab, page

    def draw(self) -> None:
        self.add_item(layout.card(*layout.from_embed(self.page), color=self.page.color))
        tabs = [
            tab_button(label, emoji, key == self.tab, self._flipper(key))
            for key, (label, emoji) in STATS_TABS.items()
        ]
        self.add_item(layout.row(*tabs))

    def _flipper(self, key: str):
        async def flip(interaction: discord.Interaction) -> None:
            await self.load(key)
            await self.show(interaction)

        return flip
