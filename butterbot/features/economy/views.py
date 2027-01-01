"""Embeds for wallets, the bank, /give and /daily."""

from collections.abc import Awaitable, Callable
from datetime import datetime

import discord

from butterbot.core import embeds, layout
from butterbot.core.clock import utcnow
from butterbot.core.embeds import Color, Icon, money
from butterbot.core.layout import OwnedLayout
from butterbot.core.logger import setup_logger
from butterbot.core.notice import Notice
from butterbot.core.views import OwnedView
from butterbot.features.economy import hints, rules, titles
from butterbot.features.economy.errors import EconomyError, NothingAvailable
from butterbot.features.economy.repository import BankAccount, InterestPaid, Moved
from butterbot.features.economy.rules import IN_BLACKJACK
from butterbot.features.economy.service import DailyClaim, EconomyService, Profile

logger = setup_logger("Economy")

STREAK_GOAL = rules.STREAK_BONUS_DAYS  # the bonus stops growing after this


def give_embed(
    giver: discord.abc.User,
    receiver: discord.abc.User,
    amount: int,
    giver_wallet: int,
    receiver_wallet: int,
) -> discord.Embed:
    embed = embeds.success(
        "Money sent",
        description=f"{giver.mention} gave **{money(amount)}** to {receiver.mention}.",
        stamped=False,
    )
    return embeds.add_lines(
        embed,
        embeds.fact(
            f"{Icon.WALLET} Your wallet",
            embeds.wallet_line(giver_wallet, giver_wallet + amount),
        ),
        embeds.fact(
            f"{Icon.WALLET} {receiver.display_name}'s wallet",
            embeds.wallet_line(receiver_wallet, receiver_wallet - amount),
        ),
    )


def give_ask_embed(
    giver: discord.abc.User, receiver: discord.abc.User, amount: int, wallet: int
) -> discord.Embed:
    share = "all of" if amount >= wallet else f"{amount * 100 // wallet}% of"
    return embeds.make(
        f"{Icon.WALLET} Give {money(amount)}?",
        description=(
            f"That's {share} your wallet, to {receiver.mention}. Press Give to send it."
        ),
        color=Color.WARNING,
        user=giver,
    )


class GiveConfirm(OwnedView):
    """Asked before /give sends more than half the wallet: Give or Cancel."""

    remove_on_timeout = True

    def __init__(
        self,
        service: EconomyService,
        giver: discord.abc.User,
        receiver: discord.abc.User,
        amount: int,
    ) -> None:
        super().__init__(
            giver.id, hint="Use `/give` to send your own money.", timeout=60
        )
        self.service, self.giver, self.receiver = service, giver, receiver
        self.amount = amount
        self.answered = False  # a second quick click must not give twice

    @discord.ui.button(label="Give", emoji="✅", style=discord.ButtonStyle.success)
    async def give(self, interaction: discord.Interaction, _button) -> None:
        if self.answered:
            return
        self.answered = True
        self.stop()
        try:
            mine, theirs = await self.service.give(
                self.giver.id, self.receiver.id, self.amount
            )
        except EconomyError as e:
            await interaction.response.edit_message(
                embed=embeds.failure("Not sent", description=e.message), view=None
            )
            return
        logger.info(f"[GIVE] {self.giver.id} -> {self.receiver.id}: {self.amount}")
        await interaction.response.edit_message(
            embed=give_embed(self.giver, self.receiver, self.amount, mine, theirs),
            view=None,
        )

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _button) -> None:
        if self.answered:
            return
        self.answered = True
        self.stop()
        await interaction.response.edit_message(
            embed=embeds.make(
                "Not sent",
                description=f"You kept your {money(self.amount)}.",
                user=self.giver,
            ),
            view=None,
        )


def daily_card(
    claim: DailyClaim, lottery: str | None = None, tip: str | None = None
) -> layout.Still:
    """/daily's public card, in parts: what was paid and the wallet, the
    streak and the next claim, then the lottery's free ticket."""
    paid = f"You got **{money(claim.total)}**"
    if claim.bonus:
        paid += f" • {money(claim.base)} + {money(claim.bonus)} streak bonus"
    top = [paid, f"**{Icon.WALLET} Wallet** " + embeds.wallet_line(
        claim.balance, claim.balance - claim.total
    )]  # fmt: skip
    if claim.streak_reset:
        top.append("⚠️ You missed a day, so your streak started over.")
    color = Color.WARNING if claim.streak_reset else Color.SUCCESS
    return _daily(
        f"{Icon.GIFT} Daily reward claimed",
        top,
        streak_text(claim.streak, claim.best, claim.next_claim_at),
        lottery,
        tip,
        color,
    )


def already_claimed_card(
    next_claim_at: datetime,
    profile: Profile,
    lottery: str | None = None,
    tip: str | None = None,
) -> layout.Still:
    """/daily again the same day, privately: where they stand instead."""
    return _daily(
        f"{Icon.TIME} Already claimed today",
        [f"**{Icon.WALLET} Wallet** " + embeds.wallet_line(profile.wallet)],
        streak_text(profile.streak, profile.best, next_claim_at),
        lottery,
        tip,
        Color.WARNING,
    )


def _daily(
    title: str,
    top: list[str],
    streak: str,
    lottery: str | None,
    tip: str | None,
    color: discord.Colour,
) -> layout.Still:
    # Parts: the money (and where more is), the streak, then the lottery.
    items = [layout.heading(title), layout.text("\n".join(top))]
    if tip:
        items.append(layout.small(f"💡 {tip}"))
    items += [layout.divider(), layout.text(streak)]
    if lottery:
        items += [layout.divider(), layout.text(lottery)]
    return layout.Still(layout.card(*items, color=color))


def streak_text(streak: int, best: int, next_claim_at: datetime) -> str:
    """The streak (and the best one), then when the next claim is and what
    it pays."""
    base, next_bonus = rules.daily_reward(streak)
    line = f"**{Icon.STREAK} Streak** **{embeds.plural(streak, 'day')}**"
    if best > streak:
        line += f" • best {embeds.plural(best, 'day')}"
    if streak > STREAK_GOAL:
        line += " • max bonus"
    return (
        f"{line}\n**{Icon.TIME} Next claim** {embeds.when(next_claim_at)} • "
        f"pays {money(base + next_bonus)}"
    )


def interest_card(paid: InterestPaid) -> layout.Still:
    """The nightly interest post."""
    lines = [
        f"**{money(paid.total)}** paid to "
        f"{embeds.plural(paid.accounts, 'bank account')} at "
        f"**{rules.INTEREST_RATE:.1%}** a day.",
    ]
    if paid.top_id is not None:
        lines.append(
            f"{Icon.MEDALS[0]} Most: <@{paid.top_id}> • +{money(paid.top_amount)}"
        )
    return layout.Still(
        layout.card(
            layout.heading(f"{Icon.BANK} Daily interest paid"),
            layout.text("\n".join(lines)),
            layout.small(
                "Money in `/bank` earns interest every night, up to its cap and "
                f"{money(rules.INTEREST_CAP)} a night."
            ),
            color=Color.SUCCESS,
        )
    )


CLAIM_ID = "daily:claim"  # fixed: reminders sent before a restart still work


class StreakReminder(layout.LastingLayout):
    """The DM sent before a daily streak breaks, with a Claim daily button
    (lasting: the DM waits hours, over restarts). Without a streak it's only
    the button, the copy cog_load registers so old reminders' clicks arrive;
    claimed, the card says so and the button is gone."""

    def __init__(
        self,
        claim: Callable[[discord.Interaction], Awaitable[None]],
        streak: int | None = None,
        claimed: bool = False,
    ) -> None:
        super().__init__()
        self.claim, self.streak, self.claimed = claim, streak, claimed
        self.redraw()

    def draw(self) -> None:
        if self.claimed:
            self.add_item(
                layout.card(
                    layout.text(
                        f"**{Icon.STREAK} Daily claimed**\nYour streak is safe."
                    ),
                    color=Color.SUCCESS,
                )
            )
            return
        button = layout.button(
            "Claim daily",
            self.claim,
            emoji=Icon.STREAK,
            style=discord.ButtonStyle.primary,
            custom_id=CLAIM_ID,
        )
        if self.streak is None:
            self.add_item(layout.row(button))
            return
        self.add_item(
            layout.card(
                layout.text(
                    f"**{Icon.STREAK} Your streak is about to break**\n"
                    f"Your **{self.streak}-day** daily streak ends "
                    f"{embeds.when(embeds.next_midnight())}. Claim before then "
                    "to keep it going!"
                ),
                layout.row(button),
                color=Color.WARNING,
            )
        )


# ---------------- The /bank panel ----------------


def interest_line(bank: BankAccount, now: datetime) -> str:
    """What tonight's interest will pay, and when."""
    if bank.balance <= 0:
        return f"Deposit to earn {rules.INTEREST_RATE:.1%} a day."
    room = bank.cap - bank.balance if bank.cap else bank.balance
    paid = min(rules.interest(bank.balance), max(room, 0))
    if paid <= 0:
        if bank.cap and bank.balance >= bank.cap:
            return "Your bank is full, so it earns no interest. Upgrade it in /shop."
        return f"Too little to earn interest yet ({rules.INTEREST_RATE:.1%} a day)."
    return (
        f"**+{money(paid)}** {embeds.relative(rules.next_reset(now))} "
        f"({rules.INTEREST_RATE:.1%} a day, up to {money(rules.INTEREST_CAP)})"
    )


def bank_card(
    user: discord.abc.User,
    wallet: int,
    bank: BankAccount,
    notice: str | None = None,
    now: datetime | None = None,
    change: int = 0,  # just moved into the bank (negative: out of it)
    profile: Profile | None = None,  # /balance: title, net worth and streak too
    daily_ready: bool | None = None,  # set on your own card: the money tip
) -> discord.ui.Container:
    """Someone's wallet, bank and tonight's interest, one per line; from
    /balance also their title, net worth and daily streak."""
    if profile is None:
        head = f"## {Icon.BANK} Bank • {user.display_name}"
    else:
        head = f"## {Icon.WALLET} Balance • {user.display_name}"
        if shown := titles.title(profile.title):
            head += f"\n**{shown.label}**"
    if notice:
        head += f"\n{notice}"
    money_lines = [
        f"**{Icon.WALLET} Wallet** {embeds.wallet_line(wallet, wallet + change)}",
        f"**{Icon.BANK} Bank (Level {bank.level})** "
        + embeds.bank_line(bank.balance, bank.cap, before=bank.balance - change),
    ]
    if profile is not None:
        money_lines.append(
            f"**{Icon.NET_WORTH} Net worth** **{money(wallet + bank.balance)}**"
        )
    items = [
        layout.top(head, user.display_avatar.url, f"{user.display_name}'s avatar"),
        layout.divider(),
        layout.text("\n".join(money_lines)),
        layout.divider(),  # the bank's interest, with how the bank works
        layout.text(f"**📈 Interest** {interest_line(bank, now or utcnow())}"),
        layout.small(
            "Paid every night • Steals can't touch your bank • Bigger banks are "
            "in /shop"
        ),
    ]
    if profile is not None:
        streak = (
            f"**{Icon.STREAK} Daily streak** {embeds.plural(profile.streak, 'day')}"
        )
        if profile.best > profile.streak:
            streak += f" • best {embeds.plural(profile.best, 'day')}"
        items += [layout.divider(), layout.text(streak)]
    if daily_ready is not None:  # your own: where more money is
        if profile is None:
            items.append(layout.divider())
        items.append(layout.small(f"💡 {rules.balance_tip(daily_ready)}"))
    return layout.card(*items)


def moved_notice(action: str, moved: Moved, asked: int, bank: BankAccount) -> str:
    if action == "deposit":
        text = f"📥 Deposited **{money(moved.amount)}**."
        if moved.amount < asked:
            text += f" Your bank is full at {money(bank.cap)}."
        return text
    return f"📤 Withdrew **{money(moved.amount)}**."


def movable_line(action: str, wallet: int, bank: BankAccount) -> str:
    """What the Deposit or Withdraw form can move, under its amount box."""
    if action == "withdraw":
        return f"In your bank: {money(bank.balance)}"
    line = f"In your wallet: {money(wallet)}"
    if bank.cap:
        line += f" • Bank space left: {money(max(bank.cap - bank.balance, 0))}"
    return line


FORM_TIMEOUT = 600  # a closed form never answers: let discord.py forget it


class AmountModal(discord.ui.Modal):
    """One money amount, typed like a command's (5k, 50%, all), for any form
    that moves or bets money."""

    def __init__(
        self,
        title: str,
        description: str,
        on_amount: Callable[[discord.Interaction, str], Awaitable[None]],
        label: str = "Amount",
    ) -> None:
        super().__init__(title=title, timeout=FORM_TIMEOUT)
        self.on_amount = on_amount
        self.amount = discord.ui.TextInput(
            placeholder="5000, 5k, 50% or all", max_length=20
        )
        self.add_item(
            discord.ui.Label(text=label, description=description, component=self.amount)
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.on_amount(interaction, self.amount.value.strip())


class BankPanel(OwnedLayout):
    """/bank (V2): the bank card, with Deposit and Withdraw under it, for its
    owner. A typed amount opens a form; "all" moves everything."""

    def __init__(
        self,
        service: EconomyService,
        user: discord.abc.User,
        wallet: int,
        bank: BankAccount,
        busy: Callable[[int], bool] = lambda user_id: False,
        profile: Profile | None = None,
        daily_ready: bool | None = None,
    ) -> None:
        super().__init__(
            user.id,
            hint="Run `/bank` to open your own.",
            timeout=300,  # it moves money from balances read when it opened
        )
        self.service, self.user, self.busy = service, user, busy
        self.wallet, self.bank, self.profile = wallet, bank, profile
        self.daily_ready = daily_ready
        self.notice: str | None = None
        self.change = 0

    def draw(self) -> None:
        self.add_item(
            bank_card(
                self.user,
                self.wallet,
                self.bank,
                self.notice,
                change=self.change,
                profile=self.profile,
                daily_ready=self.daily_ready,
            )
        )
        full = bool(self.bank.cap) and self.bank.balance >= self.bank.cap
        can_deposit = self.wallet > 0 and not full
        can_withdraw = self.bank.balance > 0

        primary = discord.ButtonStyle.primary
        self.add_item(
            layout.row(
                layout.button(
                    "Deposit", self._ask_deposit if can_deposit else None,
                    emoji="📥", style=primary,
                ),
                layout.button(
                    "Withdraw", self._ask_withdraw if can_withdraw else None,
                    emoji="📤", style=primary,
                ),
                layout.button("Deposit all", self._deposit_all if can_deposit else None),
                layout.button("Withdraw all", self._withdraw_all if can_withdraw else None),
            )
        )  # fmt: skip

    def _form(self, action: str) -> AmountModal:
        async def move(interaction: discord.Interaction, text: str) -> None:
            await self.move(interaction, action, text)

        return AmountModal(
            action.capitalize(), movable_line(action, self.wallet, self.bank), move
        )

    async def _ask_deposit(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(self._form("deposit"))

    async def _ask_withdraw(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(self._form("withdraw"))

    async def _deposit_all(self, interaction: discord.Interaction) -> None:
        await self.move(interaction, "deposit", "all")

    async def _withdraw_all(self, interaction: discord.Interaction) -> None:
        await self.move(interaction, "withdraw", "all")

    async def move(self, interaction: discord.Interaction, action: str, text: str):
        """Deposit or withdraw a typed amount, then show the result on the panel."""
        user_id = self.user.id
        self.change = 0
        if self.busy(user_id):
            self.notice = f"❌ {IN_BLACKJACK}"
        else:
            try:
                if action == "deposit":
                    asked = rules.parse_amount(text, self.wallet)
                    moved = await self.service.deposit(user_id, text)
                else:
                    asked = 0
                    moved = await self.service.withdraw(user_id, text)
                logger.info(f"[{action.upper()}] {user_id}: {moved.amount}")
                self.wallet = moved.wallet
                self.bank = await self.service.bank(user_id)
                if self.daily_ready is not None:  # claimed (or a new day) since
                    self.daily_ready = await hints.daily_ready(
                        self.service.repo, user_id, self.service.clock()
                    )
                self.notice = moved_notice(action, moved, asked, self.bank)
                self.change = moved.amount if action == "deposit" else -moved.amount
            except NothingAvailable:
                self.notice = (
                    "❌ Your bank is empty."
                    if action == "withdraw"
                    else "❌ Your wallet is empty."
                )
                self.wallet = await self.service.wallet(user_id)
                self.bank = await self.service.bank(user_id)
            except EconomyError as e:
                self.notice = f"❌ {e.message.removeprefix('❌').strip()}"
                self.wallet = await self.service.wallet(user_id)
                self.bank = await self.service.bank(user_id)
        await self.show(interaction)


# ---------------- Titles (the /equip Title tab) ----------------

NO_TITLE = "none"


class TitleChooser:
    """The Title tab of /equip: which owned title shows next to your name, or
    none. A panel draws `items(on_pick)` and passes the menu's value to `pick`."""

    def __init__(
        self, service: EconomyService, user_id: int, owned: set[str], shown: str | None
    ) -> None:
        self.service, self.user_id = service, user_id
        self.owned, self.shown = owned, shown

    def items(self, on_pick) -> list[discord.ui.Item]:
        chosen = titles.title(self.shown)
        found: list[discord.ui.Item] = [layout.heading("🏷️ Your title")]
        if not self.owned:
            cheapest = min(titles.TITLES.values(), key=lambda t: t.price)
            found.append(
                layout.text(
                    "You don't own a title yet. Buy one in /shop → Titles, from "
                    f"{money(cheapest.price)}."
                )
            )
        else:
            options = [
                discord.SelectOption(
                    label=t.name,
                    value=t.key,
                    emoji=t.emoji,
                    default=t.key == self.shown,
                )
                for t in titles.TITLES.values()
                if t.key in self.owned
            ]
            options.append(
                discord.SelectOption(
                    label="No title",
                    value=NO_TITLE,
                    emoji="🚫",
                    default=self.shown is None,
                )
            )
            select = discord.ui.Select(placeholder="Choose a title", options=options)
            select.callback = on_pick
            found += [
                layout.text(
                    f"**{chosen.label}** shows next to your name."
                    if chosen
                    else "No title shows next to your name."
                ),
                layout.row(select),
            ]
        return found

    async def pick(self, key: str) -> Notice:
        chosen = titles.title(None if key == NO_TITLE else key)
        self.shown = chosen.key if chosen else None
        await self.service.repo.show_title(self.user_id, self.shown)
        return Notice.success(
            f"**{chosen.label}** now shows next to your name."
            if chosen
            else "Title hidden: no title shows now."
        )
