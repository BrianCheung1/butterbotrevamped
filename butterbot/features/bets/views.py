"""The bet card: what's on each side, when betting closes, and how it ended.
Its buttons are lasting (the bet id is in their custom_id), so a card keeps
taking stakes after a restart and settles hours later."""

from collections.abc import Awaitable, Callable
from datetime import datetime

import discord

from butterbot.core import activity, embeds, layout
from butterbot.core.embeds import Color, Icon, money, money_short
from butterbot.core.layout import OwnedLayout
from butterbot.core.notice import Notice
from butterbot.core.replies import refuse
from butterbot.features.bets import rules
from butterbot.features.bets.repository import Bet
from butterbot.features.bets.rules import Result, Stake, Status
from butterbot.features.economy.views import FORM_TIMEOUT

Handler = Callable[[discord.Interaction, int, str], Awaitable[None]]
GONE = "Bets aren't running right now. Try again in a minute."
# What a card button does (a stake's and a result's have the side after it).
# MANAGE is "mod" so cards posted before the split keep working.
STAKE, MANAGE, RESULT = "stake", "mod", "result"
SHOWN_WINNERS = 5
SHOWN_BETTORS = 8  # names under each answer; the rest are counted
LISTED_QUESTION = 80  # a question's length in /bet list, so ten bets fit


class BetButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"bet:(?P<id>\d+):(?P<action>\w+)",
):
    """A button on a bet card; the cog's `handler` answers it."""

    handler: Handler | None = None  # set in the cog's cog_load

    def __init__(self, bet_id: int, action: str, button: discord.ui.Button) -> None:
        button.custom_id = f"bet:{bet_id}:{action}"
        super().__init__(button)
        self.bet_id, self.action = bet_id, action

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["action"], item)

    async def callback(self, interaction: discord.Interaction) -> None:
        activity.start(
            activity.from_interaction(interaction, f"A click on bet #{self.bet_id}")
        )
        if BetButton.handler is None:
            await refuse(interaction, GONE)
            return
        await BetButton.handler(interaction, self.bet_id, self.action)


def _button(
    bet_id: int, action: str, label: str, emoji: str | None, style
) -> BetButton:
    return BetButton(
        bet_id, action, discord.ui.Button(label=label, emoji=emoji, style=style)
    )


MANAGE_LABEL, RESULT_LABEL = "Manage bet", "Pick winner"
RESULT_EMOJI = "🏆"  # the Pick winner button, and the lines that name it


def escaped(text: str) -> str:
    return discord.utils.escape_markdown(discord.utils.escape_mentions(text))


def question(bet: Bet) -> str:
    return f"**{escaped(bet.question)}**" if bet.question else ""


def answer(bet: Bet, side: str) -> str:
    return escaped(bet.sides.get(side, side))


def style(label: str) -> discord.ButtonStyle:
    """Yes / Win green, No / Lose red, any other answer blue."""
    if label.lower() in rules.GOOD:
        return discord.ButtonStyle.success
    if label.lower() in rules.BAD:
        return discord.ButtonStyle.danger
    return discord.ButtonStyle.primary


def _sides(bet: Bet, stakes: list[Stake]) -> str:
    lines = []
    totals = rules.totals(stakes, bet.sides)
    wins = rules.wins(totals)
    for side, (amount, people) in totals.items():
        line = (
            f"**{answer(bet, side)}** {embeds.pill(money(amount))} "
            f"• {embeds.plural(people, 'person', 'people')}"
        )
        if bet.status == Status.OPEN and wins[side] is not None:
            line += f" • {wins_text(wins[side], amount, sum(m for m, _ in totals.values()))}"
        lines.append(line)
        given_back = bet.status == Status.REFUNDED  # nobody is on it any more
        if not given_back and (who := _bettors(stakes, side)):
            lines.append(f"-# {who}")
    return "\n".join(lines)


def wins_text(rate: float, on: int, pot: int) -> str:
    """What $1 on an answer wins if it wins, on top of the $1 back."""
    if on == pot:
        return "nobody against it yet"
    if rate < 0.1:  # rounds down to 0: still more than nothing
        return "wins **under 0.1x**"
    return f"wins **{rate:g}x**"


def _bettors(stakes: list[Stake], side: str) -> str:
    """Who's on an answer and how much, biggest first (mentions show names
    and never ping: cards are sent and edited with NO_PINGS)."""
    on = rules.bettors(stakes, side)
    shown = [f"<@{user}> {money_short(amount)}" for user, amount in on[:SHOWN_BETTORS]]
    if len(on) > SHOWN_BETTORS:
        shown.append(f"and {len(on) - SHOWN_BETTORS} more")
    return " • ".join(shown)


def _ended(bet: Bet, result: Result | None, stakes: list[Stake]) -> str:
    if bet.status == Status.SETTLED:
        line = f"{Icon.SUCCESS} **{answer(bet, bet.winner)}**"
        if bet.note:
            line += f" • {escaped(bet.note)}"
        if result is not None and result.payouts:
            # What each winner won: their payout less their own stake, which
            # only came back. Together, the money bet on the other answers.
            own = {}
            for stake in stakes:
                if stake.side == bet.winner:
                    own[stake.user_id] = own.get(stake.user_id, 0) + stake.amount
            won = sorted(
                (
                    (user, paid - own.get(user, 0))
                    for user, paid in result.payouts.items()
                ),
                key=lambda p: -p[1],
            )
            lost = sum(s.amount for s in stakes if s.side != bet.winner)
            shown = [f"<@{user}> +{money(gain)}" for user, gain in won[:SHOWN_WINNERS]]
            if len(won) > SHOWN_WINNERS:
                shown.append(f"and {len(won) - SHOWN_WINNERS} more")
            line += (
                f"\n{embeds.plural(len(won), 'winner')} shared the {money(lost)} "
                f"{losing_side(bet, stakes)}: "
                + ", ".join(shown)
                + "\n-# Winners got their own stakes back too"
            )
        return line
    why = escaped(bet.note) if bet.note else "Cancelled"
    return f"↩️ **Every stake was given back**: {why}."


def card(
    bet: Bet, stakes: list[Stake], now: datetime, result: Result | None = None
) -> discord.ui.Container:
    if bet.status != Status.OPEN:
        settled = bet.status == Status.SETTLED
        title = "Bet settled" if settled else "Bet cancelled"
        status = _ended(bet, result, stakes)
        color = Color.SUCCESS if settled else Color.NEUTRAL
    elif bet.taking(now):
        title = "Bet started"
        status = f"{Icon.TIME} Betting closes {embeds.relative(bet.closes_at)}"
        color = Color.INFO
    else:
        title = "Betting closed"
        opener_bet = any(s.user_id == bet.created_by for s in stakes)
        who = "a mod with no money on it" if opener_bet else f"<@{bet.created_by}>"
        status = (
            f"{Icon.TIME} Waiting for {who} to press **{RESULT_EMOJI} {RESULT_LABEL}**"
        )
        color = Color.WARNING
    head = (
        f"## {Icon.DICE} {title}\n{question(bet) or '-'}\n"
        f"-# Opened by <@{bet.created_by}>"
    )
    return layout.card(
        layout.text(head),
        layout.divider(),
        layout.text(_sides(bet, stakes) or "No choices"),  # an old test bet
        layout.text(status),
        layout.small(
            "Pool bet: the other answers' money goes to the winners. Wins 2x: "
            "every $1 bet wins $2, and the $1 comes back too. It changes as "
            "people bet • "
            f"Whoever opened it, or a mod, picks the winner with {RESULT_LABEL}, "
            "if they have no money on it"
        ),
        color=color,
    )


def post(
    bet: Bet, stakes: list[Stake], now: datetime, result: Result | None = None
) -> discord.ui.LayoutView:
    """The whole card: a button for each answer and Manage bet while it takes
    stakes, then Pick winner and Manage bet until it's settled, nothing after."""
    shown = card(bet, stakes, now, result)
    if bet.status != Status.OPEN:
        return layout.Still(shown)
    rows = []
    manage = _button(bet.id, MANAGE, MANAGE_LABEL, "⚙️", discord.ButtonStyle.secondary)
    if bet.taking(now):
        if bet.sides:  # a test bet from before answers were saved has none
            rows.append(
                layout.row(*(
                    _button(bet.id, f"{STAKE}_{side}", embeds.clip(label, 80),
                            None, style(label))
                    for side, label in bet.sides.items()
                ))
            )  # fmt: skip
        rows.append(layout.row(manage))
    else:  # betting has ended: the answer can be picked
        result = _button(
            bet.id, RESULT, RESULT_LABEL, RESULT_EMOJI, discord.ButtonStyle.success
        )
        rows.append(layout.row(result, manage))
    return layout.Post(shown, *rows)


def placed_line(bet: Bet, side: str, amount: int, wallet: int) -> str:
    return (
        f"You have **{money(amount)}** on **{answer(bet, side)}**. "
        f"Wallet: {money(wallet)}"
    )


def stake_title(bet: Bet, side: str, have: int = 0) -> str:
    """The stake form's title; `have`: what they already have on it."""
    verb = "Add to" if have else "Bet on"
    return embeds.clip(f"{verb} {bet.sides.get(side, side)}", 45)  # a form's limit


def stake_description(bet: Bet, side: str, wallet: int, have: int = 0) -> str:
    label = bet.sides.get(side, side)
    if have:
        text = f"You have {money(have)} on {label} • Wallet: {money(wallet)}"
    else:
        text = f"On {label} • In your wallet: {money(wallet)}"
    return embeds.clip(text, 100)


class AddTimeForm(discord.ui.Modal):
    """Manage bet's Add time: how many more minutes betting stays open."""

    def __init__(
        self,
        left: str,
        on_submit: Callable[[discord.Interaction, str], Awaitable[None]],
    ) -> None:
        super().__init__(title="Add time", timeout=FORM_TIMEOUT)
        self.done = on_submit
        self.minutes = discord.ui.TextInput(
            required=False, placeholder=str(rules.EXTEND_BY), max_length=6
        )
        self.add_item(
            discord.ui.Label(
                text="Minutes to add",
                description=embeds.clip(
                    f"{left}; {rules.EXTEND_BY} if empty, up to "
                    f"{rules.WINDOW_MAX} from now",
                    100,
                ),
                component=self.minutes,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.done(interaction, self.minutes.value or "")


def time_left(bet: Bet, now: datetime) -> str:
    """'Betting closes in 3 min', for a form (no Discord timestamps there)."""
    minutes = max(int((bet.closes_at - now).total_seconds() // 60), 0)
    if minutes < 1:
        return "Betting closes in under a minute"
    return f"Betting closes in {embeds.plural(minutes, 'min', 'min')}"


class BetForm(discord.ui.Modal):
    """/bet start: the question, its answers and how long betting stays open."""

    def __init__(
        self,
        on_submit: Callable[[discord.Interaction, str, str, str], Awaitable[None]],
    ) -> None:
        super().__init__(title="Open a bet", timeout=FORM_TIMEOUT)
        self.done = on_submit
        self.question = discord.ui.TextInput(
            placeholder="Will we win the next game?", max_length=rules.QUESTION_LEN
        )
        self.answers = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            default=rules.DEFAULT_ANSWERS,
            placeholder="Yes\nNo",
            max_length=rules.MAX_ANSWERS * (rules.ANSWER_LEN + 1),
        )
        self.minutes = discord.ui.TextInput(
            required=False, placeholder=str(rules.WINDOW), max_length=6
        )
        self.add_item(
            discord.ui.Label(
                text="Question",
                description=f"Up to {rules.QUESTION_LEN} characters",
                component=self.question,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Choices",
                description=f"{rules.MIN_ANSWERS} to {rules.MAX_ANSWERS}, one per line: "
                "Yes / No, Win / Lose, names...",
                component=self.answers,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Minutes to bet",
                description=f"{rules.WINDOW_MIN} to {rules.WINDOW_MAX}; "
                f"{rules.WINDOW} if empty",
                component=self.minutes,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.done(
            interaction,
            self.question.value.strip(),
            self.answers.value,
            self.minutes.value or "",
        )


def closed_notice(closed) -> Notice:
    """What a result did: paid out, or given back (and why)."""
    bet = closed.bet
    if bet.status == Status.SETTLED:
        return Notice.success(f"Settled: **{answer(bet, bet.winner)}**.")
    why = f": {escaped(bet.note)}" if bet.note else "."
    return Notice.info(f"↩️ Every stake was given back{why}")


class _BetPanel(OwnedLayout):
    """A private panel for a bet's opener (or a mod)."""

    private_kind = "bet"  # Manage bet and a result's Confirm replace each other

    def __init__(self, owner_id: int, bet: Bet) -> None:
        super().__init__(owner_id, timeout=300)
        self.bet = bet
        self.notice: Notice | None = None
        self.done = False  # settled or cancelled from here

    def _head(self, title: str, hint: str) -> discord.ui.Container:
        lines = f"## {title}\n{question(self.bet)}"
        if self.notice:
            lines += f"\n{self.notice}"
        return layout.card(layout.text(lines), layout.small(hint))


class ManageBet(_BetPanel):
    """Manage bet: add time or end betting early, or cancel the bet (every
    stake back)."""

    def __init__(
        self,
        owner_id: int,
        bet: Bet,
        close_betting: Callable[[discord.Interaction], Awaitable[None]],
        cancel: Callable[[discord.Interaction], Awaitable[None]],
        taking: Callable[[], bool],
        add_time: Callable[[discord.Interaction], Awaitable[None]] | None = None,
    ) -> None:
        super().__init__(owner_id, bet)
        self.close_betting, self.cancel, self.taking = close_betting, cancel, taking
        self.add_time = add_time

    def draw(self) -> None:
        self.add_item(
            self._head(
                f"⚙️ {MANAGE_LABEL}",
                "Add time keeps betting open longer • End betting now stops new "
                "bets (do it before the answer can be known) • Cancel bet gives "
                "every stake back",
            )
        )
        live = not self.done and self.bet.status == Status.OPEN
        taking = live and self.taking()
        self.add_item(
            layout.row(
                layout.button("Add time", self.add_time if taking else None,
                              emoji="⏱️"),
                layout.button("End betting now",
                              self.close_betting if taking else None,
                              emoji="🔒"),
                layout.button("Cancel bet", self.cancel if live else None, emoji="↩️",
                              style=discord.ButtonStyle.danger),
            )
        )  # fmt: skip


def payout_question(bet: Bet, side: str, stakes: list[Stake]) -> str:
    """What picking `side` would do, before it's confirmed."""
    totals = rules.totals(stakes, bet.sides)
    pot = sum(money for money, _ in totals.values())
    on, people = totals.get(side, (0, 0))
    if not on or on == pot:  # no one on it, or no one against it
        return f"Pick **{answer(bet, side)}**? No one would win anything: every stake goes back."
    lost = [s for s in stakes if s.side != side]
    return (
        f"Pay out **{answer(bet, side)}**? "
        f"{embeds.plural(people, 'person', 'people')} on it "
        f"{'shares' if people == 1 else 'share'} the {money(pot - on)} "
        f"{losing_side(bet, lost, side)}, and "
        f"{'gets their own stake' if people == 1 else 'get their own stakes'} back."
    )


def losing_side(bet: Bet, stakes: list[Stake], winner: str | None = None) -> str:
    """Where the winnings came from: "bet on **No**" when one answer lost
    money, else "bet on the other answers"."""
    winner = bet.winner if winner is None else winner
    sides = {s.side for s in stakes if s.side != winner}
    if len(sides) == 1:
        return f"bet on **{answer(bet, sides.pop())}**"
    return "bet on the other answers"


class BetResult(_BetPanel):
    """Pick winner (once betting has ended): pick the right answer, then
    Confirm what it pays out (or Back). Nothing is paid before Confirm."""

    def __init__(
        self,
        owner_id: int,
        bet: Bet,
        stakes: list[Stake],
        confirm: Callable[[discord.Interaction, str], Awaitable[None]],
        side: str | None = None,
    ) -> None:
        super().__init__(owner_id, bet)
        self.stakes, self.confirm = stakes, confirm
        self.side = side  # the answer waiting for Confirm, if one was picked

    def _pick(self, side: str | None):
        async def picked(interaction: discord.Interaction) -> None:
            self.side = side
            self.notice = None
            await self.show(interaction)

        return picked

    async def _confirm(self, interaction: discord.Interaction) -> None:
        await self.confirm(interaction, self.side)

    def draw(self) -> None:
        live = not self.done and self.bet.status == Status.OPEN
        if self.side is None or not live:
            if self.notice is None and live:
                self.notice = Notice.info("Which answer won?")
            self.add_item(
                self._head(
                    f"{RESULT_EMOJI} {RESULT_LABEL}",
                    "Press the answer that won: you'll see what it pays out before "
                    "anything is paid.",
                )
            )
            if self.bet.sides:  # a test bet from before answers were saved has none
                self.add_item(
                    layout.row(*(
                        layout.button(embeds.clip(label, 80),
                                      self._pick(side) if live else None,
                                      style=discord.ButtonStyle.primary)
                        for side, label in self.bet.sides.items()
                    ))
                )  # fmt: skip
            return
        self.notice = Notice.info(payout_question(self.bet, self.side, self.stakes))
        self.add_item(
            self._head(
                f"{RESULT_EMOJI} {RESULT_LABEL}", "This can't be undone once confirmed."
            )
        )
        self.add_item(
            layout.row(
                layout.button("Confirm", self._confirm, emoji=Icon.SUCCESS,
                              style=discord.ButtonStyle.success),
                layout.button("Back", self._pick(None)),
            )
        )  # fmt: skip


# ---------------- /bet list: the bets going on in a server ----------------


def card_url(guild_id: int, bet: Bet) -> str | None:
    if bet.message_id is None or bet.channel_id is None:
        return None
    return f"https://discord.com/channels/{guild_id}/{bet.channel_id}/{bet.message_id}"


def _ongoing_line(bet: Bet, stakes: list[Stake], now: datetime, viewer: int) -> str:
    pot = sum(s.amount for s in stakes)
    people = len({s.user_id for s in stakes})
    money_line = (
        f"{Icon.WALLET} {money(pot)} from {embeds.plural(people, 'person', 'people')}"
        if stakes
        else f"{Icon.WALLET} No bets on it yet"
    )
    asked = escaped(embeds.clip(bet.question, LISTED_QUESTION)) if bet.question else "-"
    stage = (
        f"{Icon.TIME} Betting closes {embeds.relative(bet.closes_at)}"
        if bet.taking(now)
        else f"{RESULT_EMOJI} Betting closed, waiting for the winner to be picked"
    )
    line = f"**{asked}**\n{stage}\n{money_line}"
    mine = [s for s in stakes if s.user_id == viewer]
    if mine:
        have = money(sum(s.amount for s in mine))
        side = escaped(embeds.clip(bet.sides.get(mine[0].side, mine[0].side), 40))
        line += f"\n-# You have {have} on {side}"
    return line


def ongoing(
    guild_id: int, bets: list[tuple[Bet, list[Stake]]], now: datetime, viewer: int
) -> layout.Still:
    """/bet list: each bet not settled yet in this server, with a link to its card.
    Up to OPEN_LIMIT (10) bets: 3 parts each, under Discord's 40, and
    questions shortened so the text fits."""
    items: list[discord.ui.Item] = [layout.heading(f"{Icon.DICE} Bets going on")]
    if not bets:
        items.append(layout.text("No bets right now. Open one with `/bet start`."))
    for bet, stakes in bets:
        line = _ongoing_line(bet, stakes, now, viewer)
        url = card_url(guild_id, bet)
        items.append(
            layout.section(line, layout.button("Jump to bet", url=url))
            if url
            else layout.text(line)
        )
    return layout.Still(layout.card(*items))
