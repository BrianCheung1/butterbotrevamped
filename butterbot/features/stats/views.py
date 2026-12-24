"""/stats pages (V2 card pages, shared with /player) and /leaderboard."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import discord

from butterbot.core import embeds, layout
from butterbot.core.clock import from_db_time, utcnow
from butterbot.core.embeds import Icon, money, money_short, signed, signed_short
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


@dataclass
class Page:
    """One /stats page (also a /player tab's page): its name and icon for the
    heading, 2-3 headline facts beside the avatar, the rest, and a footnote."""

    name: str
    icon: str
    headline: str
    body: list[discord.ui.Item] = field(default_factory=list)
    footnote: str | None = None


def page_items(user: discord.abc.User, page: Page) -> list[discord.ui.Item]:
    """A page in the shared shape: whose and which page beside the avatar,
    then the body, then its footnote."""
    head = f"## {page.icon} {user.display_name}\n-# {page.name}"
    if page.headline:
        head += f"\n{page.headline}"
    avatar = getattr(getattr(user, "display_avatar", None), "url", None)
    items = [layout.top(head, avatar, f"{user.display_name}'s avatar")]
    if page.body:
        items += [layout.divider(), *page.body]
    if page.footnote:
        items.append(layout.small(page.footnote))
    return items


def _rate(part: int, whole: int) -> str:
    return f"{part / whole:.0%}" if whole else "–"


def game_stats_page(stats: dict) -> Page:
    rows = [["Game", "Played", "Won", "Net"]]
    played = won = winnings = losses = 0
    for _icon, name, key in GAMES:
        n, w = stats.get(f"{key}_played", 0), stats.get(f"{key}_won", 0)
        gained = stats.get(f"{key}_total_won", 0)
        lost = stats.get(f"{key}_total_lost", 0)
        rows.append([name, f"{n:,}", _rate(w, n), signed_short(gained - lost)])
        played, won = played + n, won + w
        winnings, losses = winnings + gained, losses + lost
    net = winnings - losses
    if not played:
        return Page(
            "Games", Icon.DICE, "No games played yet.", [layout.text(NEW_PLAYER)]
        )
    return Page(
        "Games",
        Icon.DICE,
        f"**{played:,}** played • {_rate(won, played)} won • Net **{signed(net)}**",
        [
            layout.text(embeds.table(rows, right={1, 2, 3})),
            layout.text(f"Won {money_short(winnings)} • Lost {money_short(losses)}"),
        ],
        "Gambling profit on /leaderboard also counts heists and the lottery",
    )


NEW_PLAYER = (
    "**New here?** Claim /daily, earn with /mine or /fish, keep it safe in /bank, "
    "then try /roll, /slots or /blackjack."
)


def work_stats_page(stats: dict, equipped: dict) -> Page:
    rows = [["Job", "Lvl", "Trips", "Earned"]]
    lines, trips, earned = [], 0, 0
    for emoji, title, key, tool_key in WORK:
        level = stats.get(f"{key}_level", 1)
        xp = stats.get(f"{key}_xp", 0)
        n, value = stats.get(f"total_{key}", 0), stats.get(f"total_{key}_value", 0)
        trips, earned = trips + n, earned + value
        rows.append([title, str(level), f"{n:,}", money_short(value)])
        tool = equipped.get(tool_key)
        tool_text = (
            f"{tool_display_name(tool)} • +{int(tool_bonus(tool) * 100)}% pay"
            if tool
            else "no tool"
        )
        lines.append(
            f"{emoji} {title} • **{xp:,}** / {next_level_xp(level):,} XP "
            f"`{embeds.progress_bar(*level_progress(level, xp))}`\n"
            f"{Icon.TOOL} {tool_text}"
        )
    return Page(
        "Work",
        "⛏️",
        f"Earned **{money_short(earned)}** from **{trips:,}** trips",
        [
            layout.text(embeds.table(rows, right={1, 2, 3})),
            layout.text("\n".join(lines)),
        ],
    )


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


def records_page(
    records: dict,
    game_stats: dict,
    heist_stats: dict,
    now: datetime | None = None,
) -> Page:
    since = from_db_time(records.get("since"))
    footnote = "Roll, slots, blackjack and heists" + (
        f" since {embeds.date(since)}" if since else ""
    )
    if not records.get("games"):
        return Page(
            "Records",
            Icon.WIN,
            "No games played since records started. Go play one!",
            footnote=footnote,
        )
    win, loss = records.get("biggest_win", 0), records.get("biggest_loss", 0)
    best = (
        f"{Icon.WIN} Biggest win • **{signed(win)}** "
        f"{GAME_NAMES.get(records.get('biggest_win_game'), '')}"
        f"{_when(records.get('biggest_win_at'))}"
        if win
        else f"{Icon.WIN} Biggest win • –"
    )
    worst = (
        f"📉 Biggest loss • **{signed(-loss)}** "
        f"{GAME_NAMES.get(records.get('biggest_loss_game'), '')}"
        f"{_when(records.get('biggest_loss_at'))}"
        if loss
        else "📉 Biggest loss • –"
    )
    streaks = [
        f"{Icon.STREAK} Best streak • "
        f"**{embeds.plural(records.get('best_win_streak', 0), 'win')}** • worst "
        f"{embeds.plural(records.get('worst_loss_streak', 0), 'loss', 'losses')}"
    ]
    if current := streak_text(records.get("streak", 0)):
        streaks.append(f"Now • {current}")
    play = []
    if fav := favourite_game(game_stats, heist_stats):
        play.append(f"Favourite • {GAME_NAMES[fav[0]]} • {fav[1]:.0%} of games")
    nets = daily_nets(records.get("recent", []), now or utcnow())
    running, total = [], 0
    for net in nets:
        total += net
        running.append(total)
    play.append(f"Last {len(nets)} days • **{signed(total)}** `{sparkline(running)}`")
    return Page(
        "Records",
        Icon.WIN,
        f"**{records.get('games', 0):,}** games • wagered "
        f"**{money_short(records.get('wagered', 0))}**",
        [
            layout.text(f"{best}\n{worst}"),
            layout.divider(),
            layout.text("\n".join(streaks)),
            layout.divider(),
            layout.text("\n".join(play)),
        ],
        footnote,
    )


def heist_steal_page(heist: dict, steal: dict) -> Page:
    joined, won = heist.get("heists_joined", 0), heist.get("heists_won", 0)
    gained, lost = heist.get("total_loot_gained", 0), heist.get("total_loot_lost", 0)
    tried, worked = steal.get("steals_attempted", 0), steal.get("steals_successful", 0)
    stole = steal.get("total_amount_stolen", 0)
    failed = steal.get("amount_lost_to_failed_steals", 0)
    rows = [
        ["", "Tries", "Won", "Net"],
        ["Heists", f"{joined:,}", f"{won:,}", signed_short(gained - lost)],
        ["Steals", f"{tried:,}", f"{worked:,}", signed_short(stole - failed)],
    ]
    robbed = steal.get("times_stolen_from", 0)
    last = from_db_time(steal.get("last_stolen_from_at"))
    lines = [
        f"{Icon.HEIST} Heist loot • got {money_short(gained)} • lost "
        f"{money_short(lost)}",
        f"{Icon.STEAL} Stole {money_short(stole)} • lost {money_short(failed)} "
        "on failed tries",
        f"🚨 Robbed **{embeds.plural(robbed, 'time')}** for "
        f"{money_short(steal.get('amount_stolen_by_others', 0))}"
        + (f" • last {embeds.relative(last)}" if last else ""),
        "🛡️ Caught thieves for "
        f"{money_short(steal.get('amount_gained_from_failed_steals', 0))}",
    ]
    return Page(
        "Heists & steals",
        Icon.HEIST,
        f"Heists **{_rate(won, joined)}** won • Steals **{_rate(worked, tried)}** "
        "worked",
        [
            layout.text(embeds.table(rows, right={1, 2, 3})),
            layout.text("\n".join(lines)),
        ],
    )


def lottery_stats_page(stats: dict) -> Page:
    if not stats.get("draws_entered"):
        return Page("Lottery", "🎟️", "No lottery tickets yet. Try `/lottery`!")
    bought, free = stats["tickets_bought"], stats["free_tickets_used"]
    jackpots = stats["jackpots_won"]
    last = stats.get("last_win_date")
    if last:  # a draw's date: it's drawn at the next midnight UTC
        last = embeds.date(
            datetime.fromisoformat(last).replace(tzinfo=UTC) + timedelta(days=1)
        )
    won, spent = stats["total_won"], stats["spent"]
    jackpot = (
        f"💎 Jackpots • **{jackpots}** won • biggest {money(stats['biggest_win'])}"
        + (f"\n📅 Last jackpot • {last}" if last else "")
        if jackpots
        else "💎 Jackpots • none yet"
    )
    return Page(
        "Lottery",
        "🎟️",
        f"**{bought + free:,}** tickets in **{embeds.plural(stats['draws_entered'], 'draw')}**"
        f" • Net **{signed(won - spent)}**",
        [
            layout.text(
                f"🎟️ Tickets • **{bought:,}** bought • {free:,} free\n"
                f"{jackpot}\n"
                f"{Icon.WALLET} Money • won {money(won)} • spent {money(spent)}"
            )
        ],
    )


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
        build: Callable[[str], Awaitable[Page]],
    ) -> None:
        super().__init__(
            owner_id, hint="Run `/stats` to look for yourself.", timeout=UNTIL_RESTART
        )
        self.user, self.tab, self.build = user, show, build
        self.page: Page | None = None

    async def load(self, tab: str | None = None) -> None:
        """Build a tab's page (the open one before the first draw), then open
        it: tab and page change together, so a slow page can't end up under
        another tab."""
        tab = tab or self.tab
        page = await self.build(tab)
        self.tab, self.page = tab, page

    def draw(self) -> None:
        self.add_item(layout.card(*page_items(self.user, self.page)))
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
