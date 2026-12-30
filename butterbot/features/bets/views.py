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


TOOLS = "Bet tools"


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
    pays = rules.pays(totals)
    for side, (amount, people) in totals.items():
        line = (
            f"**{answer(bet, side)}** {embeds.pill(money(amount))} "
            f"• {embeds.plural(people, 'person', 'people')}"
        )
        if bet.status == Status.OPEN and pays[side] is not None:
            line += f" • pays **{pays[side]:g}x**"
        lines.append(line)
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
    head = f"## {Icon.DICE} Bet #{bet.id}\n{question(bet) or '-'}\n-# Opened by <@{bet.created_by}>"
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
        layout.text(_sides(bet, stakes) or "No choices"),  # an old test bet
        layout.text(status),
        layout.small(
            "Pool bet: the other answers' money goes to the winners, so what an "
            "answer pays changes as people bet • "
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
                _button(bet.id, f"{STAKE}_{side}", embeds.clip(label, 80), None,
                        style(label))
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
    """/bet: the question, its answers and how long betting stays open."""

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


class ModTools(OwnedLayout):
    """The private tools of a bet's opener (or a mod): end betting early,
    post the right answer once betting has ended, or cancel the bet (every
    stake back)."""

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
            else "End betting before the answer can be known, then post it. "
            "Cancel gives every stake back."
        )
        self.add_item(layout.card(layout.text(lines), layout.small(hint)))
        live = not self.done

        def pick(side: str):
            async def picked(interaction: discord.Interaction) -> None:
                await self.settle(interaction, side)

            return picked

        if self.bet.sides:  # a test bet from before answers were saved has none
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
                layout.button("End betting now",
                              self.close_betting if live and not ready else None,
                              emoji="🔒"),
                layout.button("Cancel bet", self.cancel if live else None,
                              emoji="↩️"),
            )
        )  # fmt: skip
