"""The bet card: what's on each side, when betting closes, and how it ended.
Its buttons are lasting (the bet id is in their custom_id), so a card keeps
taking stakes after a restart and settles hours later."""

from collections.abc import Awaitable, Callable
from datetime import datetime

import discord

from butterbot.core import activity, embeds, layout
from butterbot.core.embeds import Color, Icon, money
from butterbot.core.layout import OwnedLayout
from butterbot.core.notice import Notice
from butterbot.core.replies import refuse
from butterbot.features.bets import rules
from butterbot.features.bets.repository import Bet
from butterbot.features.bets.rules import Result, Stake, Status
from butterbot.features.economy.views import FORM_TIMEOUT

Handler = Callable[[discord.Interaction, int, str], Awaitable[None]]
GONE = "Bets aren't running right now. Try again in a minute."
STAKE, MOD = "stake", "mod"  # what a card button does, before its side
SHOWN_WINNERS = 5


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


ICONS = {rules.WIN: Icon.WIN, rules.LOSE: Icon.LOSS}  # Win / Lose bets
STYLES = {
    rules.WIN: discord.ButtonStyle.success,
    rules.LOSE: discord.ButtonStyle.danger,
}
TOOLS = "Bet tools"


def escaped(text: str) -> str:
    return discord.utils.escape_markdown(discord.utils.escape_mentions(text))


def question(bet: Bet) -> str:
    if bet.question:
        return f"**{escaped(bet.question)}**"
    return f"Will **{bet.player}** win their next game?"


def answer(bet: Bet, side: str) -> str:
    """One answer as the card shows it: Win / Lose with their icons."""
    label = escaped(bet.sides.get(side, side))
    icon = ICONS.get(side) if not bet.answers else None
    return f"{icon} {label}" if icon else label


def _sides(bet: Bet, stakes: list[Stake]) -> str:
    lines = []
    for side, (amount, people) in rules.totals(stakes, bet.sides).items():
        lines.append(
            f"**{answer(bet, side)}** {embeds.pill(money(amount))} "
            f"• {embeds.plural(people, 'person', 'people')}"
        )
    return "\n".join(lines)


def _ended(bet: Bet, result: Result | None, stakes: list[Stake]) -> str:
    if bet.status == Status.SETTLED:
        line = f"{Icon.SUCCESS} **{answer(bet, bet.winner)}**"
        if bet.note:
            line += f" • {escaped(bet.note)}"
        if result is not None and result.payouts:
            pot = sum(s.amount for s in stakes) - sum(result.refunds.values())
            won = sorted(result.payouts.items(), key=lambda p: -p[1])
            shown = [f"<@{user}> {money(paid)}" for user, paid in won[:SHOWN_WINNERS]]
            if len(won) > SHOWN_WINNERS:
                shown.append(f"and {len(won) - SHOWN_WINNERS} more")
            line += f"\n{embeds.plural(len(won), 'winner')} shared {money(pot)}: "
            line += ", ".join(shown)
        return line
    why = escaped(bet.note) if bet.note else "Cancelled"
    return f"↩️ **Every stake was given back**: {why}."


def card(
    bet: Bet, stakes: list[Stake], now: datetime, result: Result | None = None
) -> discord.ui.Container:
    head = f"## {Icon.DICE} Bet #{bet.id}\n{question(bet)}\n-# Opened by <@{bet.created_by}>"
    if bet.status != Status.OPEN:
        status, color = (
            _ended(bet, result, stakes),
            (Color.SUCCESS if bet.status == Status.SETTLED else Color.NEUTRAL),
        )
    elif bet.taking(now):
        status = f"{Icon.TIME} Betting closes {embeds.relative(bet.closes_at)}"
        color = Color.INFO
    else:
        status = f"{Icon.TIME} Betting closed • waiting for the result"
        color = Color.WARNING
    return layout.card(
        layout.text(head),
        layout.divider(),
        layout.text(_sides(bet, stakes)),
        layout.text(status),
        layout.small(
            "Pool bet: the other answers' money goes to the winners • "
            "Whoever opened it, or a mod, posts the result"
        ),
        color=color,
    )


def post(
    bet: Bet, stakes: list[Stake], now: datetime, result: Result | None = None
) -> discord.ui.LayoutView:
    """The whole card: a button for each answer while it takes stakes, Bet
    tools until it's settled, nothing after."""
    shown = card(bet, stakes, now, result)
    if bet.status != Status.OPEN:
        return layout.Still(shown)
    rows = []
    if bet.taking(now):
        rows.append(
            layout.row(*(
                _button(bet.id, f"{STAKE}_{side}", embeds.clip(label, 80),
                        None if bet.answers else ICONS.get(side),
                        discord.ButtonStyle.primary if bet.answers
                        else STYLES.get(side, discord.ButtonStyle.primary))
                for side, label in bet.sides.items()
            ))
        )  # fmt: skip
    rows.append(
        layout.row(_button(bet.id, MOD, TOOLS, "🛠️", discord.ButtonStyle.secondary))
    )
    return layout.Post(shown, *rows)


def placed_line(bet: Bet, side: str, amount: int, wallet: int) -> str:
    return (
        f"You have **{money(amount)}** on **{answer(bet, side)}**. "
        f"Wallet: {money(wallet)}"
    )


def stake_title(bet: Bet, side: str) -> str:
    return embeds.clip(f"Bet on {bet.sides.get(side, side)}", 45)  # a form's limit


def stake_description(bet: Bet, side: str, wallet: int) -> str:
    return embeds.clip(
        f"On {bet.sides.get(side, side)} • In your wallet: {money(wallet)}", 100
    )


class BetForm(discord.ui.Modal):
    """/bet without a player: the question and its answers."""

    def __init__(
        self, on_submit: Callable[[discord.Interaction, str, str], Awaitable[None]]
    ) -> None:
        super().__init__(title="Open a bet", timeout=FORM_TIMEOUT)
        self.done = on_submit
        self.question = discord.ui.TextInput(
            placeholder="Who tops the scoreboard tonight?",
            max_length=rules.QUESTION_LEN,
        )
        self.answers = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="Atomic\nJett\nSage",
            max_length=rules.MAX_ANSWERS * (rules.ANSWER_LEN + 1),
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
                text="Answers",
                description=f"{rules.MIN_ANSWERS} to {rules.MAX_ANSWERS}, one per line, "
                f"up to {rules.ANSWER_LEN} characters each",
                component=self.answers,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.done(interaction, self.question.value.strip(), self.answers.value)


def closed_notice(closed) -> Notice:
    """What a result did: paid out, or given back (and why)."""
    bet = closed.bet
    if bet.status == Status.SETTLED:
        return Notice.success(f"Settled: **{answer(bet, bet.winner)}**.")
    why = f": {escaped(bet.note)}" if bet.note else "."
    return Notice.info(f"↩️ Every stake was given back{why}")


class ModTools(OwnedLayout):
    """The private tools of a bet's opener (or a mod): close betting early,
    post the right answer once betting has closed, or give every stake back."""

    def __init__(
        self,
        owner_id: int,
        bet: Bet,
        cancel: Callable[[discord.Interaction], Awaitable[None]],
        close_betting: Callable[[discord.Interaction], Awaitable[None]],
        settle: Callable[[discord.Interaction, str], Awaitable[None]],
        can_settle: Callable[[], bool],
    ) -> None:
        super().__init__(owner_id, timeout=300)
        self.bet, self.cancel, self.close_betting = bet, cancel, close_betting
        self.settle, self.can_settle = settle, can_settle
        self.notice: Notice | None = None
        self.done = False  # settled or given back from here

    def draw(self) -> None:
        lines = f"## 🛠️ Bet #{self.bet.id}\n{question(self.bet)}"
        if self.notice:
            lines += f"\n{self.notice}"
        ready = self.can_settle()
        hint = (
            "Press the right answer: it pays out right away."
            if ready
            else "Close betting before the answer can be known, then post it."
        )
        self.add_item(layout.card(layout.text(lines), layout.small(hint)))
        live = not self.done

        def pick(side: str):
            async def picked(interaction: discord.Interaction) -> None:
                await self.settle(interaction, side)

            return picked

        self.add_item(
            layout.row(*(
                layout.button(embeds.clip(label, 80),
                              pick(side) if ready and live else None,
                              emoji=Icon.SUCCESS, style=discord.ButtonStyle.success)
                for side, label in self.bet.sides.items()
            ))
        )  # fmt: skip
        self.add_item(
            layout.row(
                layout.button("Close betting",
                              self.close_betting if live and not ready else None,
                              emoji="🔒"),
                layout.button("Give every stake back", self.cancel if live else None,
                              emoji="↩️"),
            )
        )  # fmt: skip
