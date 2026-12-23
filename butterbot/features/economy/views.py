"""Embeds for wallets, the bank, /give and /daily."""

from collections.abc import Awaitable, Callable
from datetime import datetime

import discord

from butterbot.core import embeds, layout
from butterbot.core.clock import utcnow
from butterbot.core.embeds import Color, Icon, money, signed
from butterbot.core.layout import OwnedLayout
from butterbot.core.logger import setup_logger
from butterbot.core.notice import Notice
from butterbot.core.views import OwnedView
from butterbot.features.economy import rules, titles
from butterbot.features.economy.errors import EconomyError, NothingAvailable
from butterbot.features.economy.repository import BankAccount, InterestPaid, Moved
from butterbot.features.economy.rules import IN_BLACKJACK
from butterbot.features.economy.service import DailyClaim, EconomyService, Profile

logger = setup_logger("Economy")

STREAK_GOAL = rules.STREAK_BONUS_DAYS  # the bar fills as the bonus grows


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
        user=giver,
    )
    embed.add_field(
        name=f"{Icon.WALLET} Your wallet",
        value=embeds.wallet_line(giver_wallet, giver_wallet + amount),
        inline=True,
    )
    embed.add_field(
        name=f"{Icon.WALLET} {receiver.display_name}'s wallet",
        value=embeds.wallet_line(receiver_wallet, receiver_wallet - amount),
        inline=True,
    )
    return embed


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


def daily_embed(user: discord.abc.User, claim: DailyClaim) -> discord.Embed:
    embed = embeds.success(
        f"{Icon.GIFT} Daily reward claimed",
        description=f"You received **{money(claim.total)}**!",
        user=user,
    )
    embed.add_field(
        name="Reward",
        value=(
            f"Base: {money(claim.base)}\n"
            f"Streak bonus: {signed(claim.bonus)}\n"
            f"**Total: {money(claim.total)}**"
        ),
        inline=True,
    )
    streak_field(embed, claim.streak, claim.best)
    embed.add_field(
        name=f"{Icon.WALLET} Wallet",
        value=embeds.wallet_line(claim.balance, claim.balance - claim.total),
        inline=True,
    )
    embed.add_field(
        name=f"{Icon.TIME} Next claim",
        value=embeds.when(claim.next_claim_at),
        inline=False,
    )
    if claim.streak_reset:
        embed.color = Color.WARNING
        embed.set_footer(text="⚠️ You missed a day, so your streak started over.")
    return embed


def streak_field(embed: discord.Embed, streak: int, best: int = 0) -> None:
    """The streak bar, what tomorrow's claim pays, and the best streak."""
    base, next_bonus = rules.daily_reward(streak)
    embed.add_field(
        name=f"{Icon.STREAK} Streak: {embeds.plural(streak, 'day')}",
        value=(
            f"`{embeds.progress_bar(min(streak, STREAK_GOAL), STREAK_GOAL)}`\n"
            + (
                "Max bonus reached!"
                if streak > STREAK_GOAL
                else f"Tomorrow: **{money(base + next_bonus)}**"
            )
            + (f"\n-# Best: {embeds.plural(best, 'day')}" if best > streak else "")
        ),
        inline=True,
    )


def already_claimed_embed(
    user: discord.abc.User, next_claim_at: datetime, profile: Profile
) -> discord.Embed:
    embed = embeds.make(
        f"{Icon.TIME} Already claimed today",
        description=(
            "You've already claimed your daily today. Come back "
            f"{embeds.when(next_claim_at)}."
        ),
        color=Color.WARNING,
        user=user,
    )
    streak_field(embed, profile.streak, profile.best)
    embed.add_field(
        name=f"{Icon.WALLET} Wallet", value=f"**{money(profile.wallet)}**", inline=True
    )
    return embed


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
            layout.small("Money in `/bank` earns interest every night, up to its cap."),
            color=Color.SUCCESS,
        )
    )


def streak_reminder_embed(streak: int) -> discord.Embed:
    return embeds.warning(
        "Your streak is about to break",
        description=(
            f"{Icon.STREAK} Your **{streak}-day** daily streak ends "
            f"{embeds.when(embeds.next_midnight())}. Use `/daily` before then to "
            "keep it going!"
        ),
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
        f"({rules.INTEREST_RATE:.1%} a day)"
    )


def bank_card(
    user: discord.abc.User,
    wallet: int,
    bank: BankAccount,
    notice: str | None = None,
    now: datetime | None = None,
    change: int = 0,  # just moved into the bank (negative: out of it)
    profile: Profile | None = None,  # /balance: title, net worth and streak too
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
    lines = (
        f"**{Icon.WALLET} Wallet** {embeds.wallet_line(wallet, wallet + change)}\n"
        f"**{Icon.BANK} Bank (Level {bank.level})** "
        + embeds.bank_line(bank.balance, bank.cap, before=bank.balance - change)
    )
    if profile is not None:
        streak = embeds.plural(profile.streak, "day")
        if profile.best > profile.streak:
            streak += f" (best {profile.best})"
        lines += (
            f"\n**{Icon.NET_WORTH} Net worth** **{money(wallet + bank.balance)}**"
            f"\n**{Icon.STREAK} Daily streak** {streak}"
        )
    return layout.card(
        layout.section(head, discord.ui.Thumbnail(user.display_avatar.url)),
        layout.divider(),
        layout.text(lines),
        layout.text(f"**📈 Interest** {interest_line(bank, now or utcnow())}"),
        layout.small(
            "Interest is paid every night • Steals can't touch your bank • "
            "Bigger banks are in /shop"
        ),
    )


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
    ) -> None:
        super().__init__(
            user.id,
            hint="Run `/bank` to open your own.",
            timeout=300,  # it moves money from balances read when it opened
        )
        self.service, self.user, self.busy = service, user, busy
        self.wallet, self.bank, self.profile = wallet, bank, profile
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


# ---------------- /title ----------------

NO_TITLE = "none"


class TitlePicker(OwnedLayout):
    """/title: choose which owned title shows next to your name, or none.
    It stays open after a pick, so you can try another."""

    def __init__(
        self, service: EconomyService, user_id: int, owned: set[str], shown: str | None
    ) -> None:
        super().__init__(user_id, hint="Run `/title` to choose your own.", timeout=180)
        self.service, self.user_id = service, user_id
        self.owned, self.shown = owned, shown
        self.notice: Notice | None = None

    def draw(self) -> None:
        chosen = titles.title(self.shown)
        options = [
            discord.SelectOption(
                label=t.name, value=t.key, emoji=t.emoji, default=t.key == self.shown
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
        select.callback = self._pick
        items = [
            layout.heading("🏷️ Your title"),
            layout.text(
                f"**{chosen.label}** shows next to your name."
                if chosen
                else "No title shows next to your name."
            ),
            layout.row(select),
        ]
        if self.notice:
            items.append(layout.text(self.notice.text))
        items.append(
            layout.small(
                "Titles show next to your name on /balance and the leaderboards."
            )
        )
        color = self.notice.color if self.notice else Color.INFO
        self.add_item(layout.card(*items, color=color))

    async def _pick(self, interaction: discord.Interaction) -> None:
        key = interaction.data["values"][0]
        chosen = titles.title(None if key == NO_TITLE else key)
        self.shown = chosen.key if chosen else None
        await self.service.repo.show_title(self.user_id, self.shown)
        self.notice = Notice.success(
            f"**{chosen.label}** now shows next to your name."
            if chosen
            else "Title hidden: no title shows now."
        )
        await self.show(interaction)


def no_titles_embed() -> discord.Embed:
    cheapest = min(titles.TITLES.values(), key=lambda t: t.price)
    return embeds.info(
        "🏷️ Titles",
        description=(
            "You don't own a title yet. Titles show next to your name on "
            "/balance and the leaderboards.\n"
            f"-# 💡 Buy one in /shop → Titles, from {money(cheapest.price)}."
        ),
    )
