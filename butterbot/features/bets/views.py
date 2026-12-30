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


def _button(bet_id: int, action: str, label: str, emoji: str, style) -> BetButton:
    return BetButton(
        bet_id, action, discord.ui.Button(label=label, emoji=emoji, style=style)
    )


def question(bet: Bet) -> str:
    return f"Will **{bet.player}** win their next game?"


def _sides(stakes: list[Stake]) -> str:
    lines = []
    for side, (amount, people) in rules.totals(stakes).items():
        icon = Icon.WIN if side == rules.WIN else Icon.LOSS
        lines.append(
            f"**{icon} {rules.SIDES[side]}** {embeds.pill(money(amount))} "
            f"• {embeds.plural(people, 'person', 'people')}"
        )
    return "\n".join(lines)


def _ended(bet: Bet, result: Result | None, stakes: list[Stake]) -> str:
    if bet.status == Status.SETTLED:
        side = rules.SIDES[bet.winner]
        line = f"{Icon.SUCCESS} **{side}**"
        if bet.note:
            line += f" • {discord.utils.escape_markdown(bet.note)}"
        if result is not None and result.payouts:
            pot = sum(s.amount for s in stakes) - sum(result.refunds.values())
            won = sorted(result.payouts.items(), key=lambda p: -p[1])
            shown = [f"<@{user}> {money(paid)}" for user, paid in won[:SHOWN_WINNERS]]
            if len(won) > SHOWN_WINNERS:
                shown.append(f"and {len(won) - SHOWN_WINNERS} more")
            line += f"\n{embeds.plural(len(won), 'winner')} shared {money(pot)}: "
            line += ", ".join(shown)
        return line
    why = discord.utils.escape_markdown(bet.note) if bet.note else "Cancelled"
    return f"↩️ **Every stake was given back**: {why}."


def card(
    bet: Bet, stakes: list[Stake], now: datetime, result: Result | None = None
) -> discord.ui.Container:
    head = f"## {Icon.DICE} Bet #{bet.id}\n{question(bet)}"
    if bet.status != Status.OPEN:
        status, color = (
            _ended(bet, result, stakes),
            (Color.SUCCESS if bet.status == Status.SETTLED else Color.NEUTRAL),
        )
    elif bet.taking(now):
        status = f"{Icon.TIME} Betting closes {embeds.relative(bet.closes_at)}"
        color = Color.INFO
    else:
        status = f"{Icon.TIME} Betting closed • a mod posts the result after the game"
        color = Color.WARNING
    return layout.card(
        layout.text(head),
        layout.divider(),
        layout.text(_sides(stakes)),
        layout.text(status),
        layout.small(
            "Pool bet: the losing side's money goes to the winners • "
            "A mod posts the result"
        ),
        color=color,
    )


def post(
    bet: Bet, stakes: list[Stake], now: datetime, result: Result | None = None
) -> discord.ui.LayoutView:
    """The whole card: stake buttons while it takes stakes, a mod button
    until it's settled, nothing after."""
    shown = card(bet, stakes, now, result)
    if bet.status != Status.OPEN:
        return layout.Still(shown)
    buttons = []
    if bet.taking(now):
        buttons += [
            _button(bet.id, f"{STAKE}_{rules.WIN}", "Bet Win", Icon.WIN,
                    discord.ButtonStyle.success),
            _button(bet.id, f"{STAKE}_{rules.LOSE}", "Bet Lose", Icon.LOSS,
                    discord.ButtonStyle.danger),
        ]  # fmt: skip
    buttons.append(
        _button(bet.id, MOD, "Mod tools", "🛠️", discord.ButtonStyle.secondary)
    )
    return layout.Post(shown, layout.row(*buttons))


def placed_line(side: str, amount: int, wallet: int) -> str:
    return (
        f"You have **{money(amount)}** on **{rules.SIDES[side]}**. "
        f"Wallet: {money(wallet)}"
    )


def stake_description(side: str, wallet: int) -> str:
    return f"On {rules.SIDES[side]} • In your wallet: {money(wallet)}"


def closed_notice(closed) -> Notice:
    """What a mod's result did: paid out, or given back (and why)."""
    bet = closed.bet
    if bet.status == Status.SETTLED:
        return Notice.success(f"Settled: **{rules.SIDES[bet.winner]}**.")
    why = f": {bet.note}" if bet.note else "."
    return Notice.info(f"↩️ Every stake was given back{why}")


class ModTools(OwnedLayout):
    """A mod's private tools for one bet: close betting early, post the
    result once betting has closed, or give every stake back."""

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
            "Post the result once their game is over: it pays out right away."
            if ready
            else "Close betting when their game starts, then post the result after it."
        )
        self.add_item(layout.card(layout.text(lines), layout.small(hint)))

        async def won(interaction: discord.Interaction) -> None:
            await self.settle(interaction, rules.WIN)

        async def lost(interaction: discord.Interaction) -> None:
            await self.settle(interaction, rules.LOSE)

        live = not self.done
        can_settle = ready and live
        self.add_item(
            layout.row(
                layout.button("They won", won if can_settle else None, emoji=Icon.WIN,
                              style=discord.ButtonStyle.success),
                layout.button("They lost", lost if can_settle else None,
                              emoji=Icon.LOSS, style=discord.ButtonStyle.danger),
                layout.button("Close betting",
                              self.close_betting if live and not ready else None,
                              emoji="🔒"),
                layout.button("Give every stake back", self.cancel if live else None,
                              emoji="↩️"),
            )
        )  # fmt: skip
