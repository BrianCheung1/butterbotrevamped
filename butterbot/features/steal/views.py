"""Embeds for /steal, the list of protected players, and the /steal panel:
how stealing works, your status, who's protected, and a menu of players you
can rob right now, with a preview before each steal."""

from collections.abc import Callable
from datetime import datetime

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Color, Icon, money, money_short
from butterbot.core.layout import OwnedLayout
from butterbot.core.logger import setup_logger
from butterbot.core.views import OwnedView
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import explain, money_hint_for
from butterbot.features.economy.rules import IN_BLACKJACK
from butterbot.features.steal import rules
from butterbot.features.steal.repository import StealOutcome, Target
from butterbot.features.steal.rules import FAIL_PENALTY, MIN_BALANCE_TO_STEAL
from butterbot.features.steal.service import StealService


def steal_embed(
    thief: discord.abc.User, target: discord.abc.User, outcome: StealOutcome
) -> discord.Embed:
    if outcome.success:
        percent = outcome.amount / outcome.target_balance * 100
        embed = embeds.success(
            f"{Icon.STEAL} Clean getaway!",
            description=(
                f"You stole **{money(outcome.amount)}** from {target.mention} "
                f"({percent:.1f}% of their wallet)."
            ),
            user=thief,
        )
    else:
        embed = embeds.failure(
            "🚨 Caught red-handed!",
            description=(
                f"{target.mention} caught you. You paid them **{money(outcome.amount)}** "
                f"({FAIL_PENALTY:g}× what you tried to take)."
            ),
            user=thief,
        )
    embed.add_field(
        name=f"{Icon.WALLET} Your wallet",
        value=embeds.wallet_line(outcome.thief_after, outcome.thief_balance),
        inline=True,
    )
    embed.add_field(
        name=f"{Icon.WALLET} {target.display_name}'s wallet",
        value=embeds.wallet_line(outcome.target_after, outcome.target_balance),
        inline=True,
    )
    embed.add_field(
        name="🎯 Odds",
        value=f"**{outcome.chance:.0%}**",
        inline=True,
    )
    if outcome.next_steal_at:
        embed.add_field(
            name=f"{Icon.TIME} Steal again",
            value=embeds.relative(outcome.next_steal_at),
            inline=True,
        )
    if outcome.protected_until:
        embed.add_field(
            name=f"🛡️ {target.display_name} is safe",
            value=f"until {embeds.relative(outcome.protected_until)}",
            inline=True,
        )
    return embed


PROTECTED_PER_PAGE = 10


def protected_line(member: discord.abc.User, ready: datetime) -> str:
    return f"{member.mention} • safe {embeds.relative(ready)}"


class ProtectedScreen(layout.PagedList):
    """Who can't be stolen from yet, and when they can be (private)."""

    def __init__(
        self, rows: list[tuple[discord.Member, datetime]], interaction
    ) -> None:
        super().__init__(
            interaction.user.id,
            rows,
            PROTECTED_PER_PAGE,
            hint="Run `/steal` to see the list.",
            origin=interaction,
            timeout=300,  # private: only editable for 15 minutes
        )

    def page_items(self, rows: list, start: int) -> list[discord.ui.Item]:
        lines = [
            f"{i}. {protected_line(member, ready)}"
            for i, (member, ready) in enumerate(rows, start + 1)
        ]
        anyone = (
            f"Anyone else with {money(MIN_BALANCE_TO_STEAL)}+ in their wallet "
            "can be robbed with `/steal user:`."
        )
        about = (
            "Robbed recently, so they can't be stolen from yet."
            if lines
            else "Nobody is protected right now."
        )
        items = [layout.heading("🛡️ Protected players"), layout.text(about)]
        if lines:
            items.append(layout.text("\n".join(lines)))
        items.append(self.footer(anyone))
        return items


async def protected_rows(service, guild: discord.Guild) -> list:
    """(member, safe until) for this server's protected players."""
    return [
        (member, ready)
        for user_id, ready in await service.protected()
        if (member := guild.get_member(user_id)) and not member.bot
    ]


class ProtectedButton(OwnedView):
    """A 🛡️ Protected players button under a steal result."""

    remove_on_timeout = True

    def __init__(self, service) -> None:
        super().__init__(None, timeout=300)
        self.service = service
        self.message: discord.Message | None = None

    @discord.ui.button(label="Protected players", emoji="🛡️")
    async def show(self, interaction: discord.Interaction, button) -> None:
        rows = await protected_rows(self.service, interaction.guild)
        await ProtectedScreen(rows, interaction).open(interaction, ephemeral=True)


# ---------------- The /steal panel ----------------

logger = setup_logger("Steal")

MENU_SIZE = 25  # Discord's limit for a select menu


def _hours(delta) -> str:
    hours = delta.total_seconds() / 3600
    return f"{hours:g} hour" + ("" if hours == 1 else "s")


def how_it_works() -> str:
    low, high = rules.THEFT_TIERS[0]
    top = rules.THEFT_TIERS[-1][1]
    return (
        f"• Success is **{rules.BASE_SUCCESS_RATE:.0%}**, rising to "
        f"**{rules.BASE_SUCCESS_RATE + rules.WEALTH_BONUS:.0%}** against wallets "
        f"of {money_short(rules.WEALTH_FOR_FULL_BONUS)} or more.\n"
        f"• You take **{low:.0%}–{top:.0%}** of their wallet (usually "
        f"{low:.0%}–{high:.1%}). Above {money_short(rules.TAPER_FROM)} only a "
        f"tenth of each extra coin counts, and the most is "
        f"{money(rules.MAX_TAKE)}.\n"
        f"• Get caught and you pay them **{rules.FAIL_PENALTY:g}×** what you "
        "tried to take.\n"
        f"• Both of you need **{money(rules.MIN_BALANCE_TO_STEAL)}+** in your "
        f"wallet. After a try you wait {_hours(rules.STEAL_COOLDOWN)}; someone "
        f"who was robbed is safe for {_hours(rules.STOLEN_FROM_COOLDOWN)}.\n"
        "-# Keep money in /bank: steals only take from wallets."
    )


def target_label(target: Target) -> str:
    low, high = target.usual
    return (
        f"{target.chance:.0%} • usually {money_short(low)}–{money_short(high)} "
        f"• risk up to {money_short(target.risk)}"
    )


class StealPanel(OwnedLayout):
    """Private to the thief. The result of a steal is posted in the channel."""

    def __init__(
        self,
        service: StealService,
        guild: discord.Guild,
        thief: discord.Member,
        busy: Callable[[int], bool] = lambda user_id: False,
    ) -> None:
        super().__init__(
            thief.id, hint="Run `/steal` to pick your own target.", timeout=300
        )
        self.service, self.guild, self.thief, self.busy = service, guild, thief, busy
        self.wallet = 0
        self.ready_at: datetime | None = None
        self.targets: list[Target] = []
        self.protected: list[tuple[discord.Member, datetime]] = []
        self.chosen: Target | None = None
        self.blocked: str | None = None  # why the thief can't steal right now
        self.notice: str | None = None  # the last steal's result
        self.menu: discord.ui.Select | None = None

    # ---------------- State ----------------

    def _member(self, user_id: int) -> discord.Member | None:
        member = self.guild.get_member(user_id)
        return member if member is not None and not member.bot else None

    async def refresh(self) -> None:
        user_id = self.thief.id
        self.wallet = await self.service.wallet(user_id)
        self.ready_at = await self.service.ready_at(user_id)
        members = {m.id for m in self.guild.members if not m.bot}
        self.targets = [
            t
            for t in await self.service.targets(user_id, members)
            # Only players the menu can name, so its count matches the footer.
            if not self.busy(t.user_id) and self._member(t.user_id)
        ][:MENU_SIZE]
        self.protected = await protected_rows(self.service, self.guild)
        self.blocked = await self._blocked()
        self.chosen = None
        self.redraw()

    async def _blocked(self) -> str | None:
        if self.busy(self.thief.id):
            return IN_BLACKJACK
        if self.ready_at:
            return f"You can steal again {embeds.relative(self.ready_at)}."
        if self.wallet < rules.MIN_BALANCE_TO_STEAL:
            hint = await money_hint_for(self.service.repo.economy, self.thief.id)
            return (
                f"You need {money(rules.MIN_BALANCE_TO_STEAL)} in your wallet "
                f"to steal.\n{hint}"
            )
        if not self.targets:
            return "Nobody here can be robbed right now."
        return None

    # ---------------- Screen ----------------

    def draw(self) -> None:
        if self.chosen is not None:
            self._draw_preview()
            return
        items: list[discord.ui.Item] = [layout.heading(f"{Icon.STEAL} Steal")]
        if self.notice:
            items.append(layout.text(self.notice))
        status = "✅ Ready to steal" if self.blocked is None else f"⛔ {self.blocked}"
        items += [
            layout.text(how_it_works()),
            layout.divider(),
            layout.text(f"**You**\n{Icon.WALLET} {money(self.wallet)}\n{status}"),
        ]
        if self.protected:
            shown = self.protected[:PROTECTED_PER_PAGE]
            lines = [protected_line(member, ready) for member, ready in shown]
            more = len(self.protected) - len(shown)
            if more:
                lines.append(f"…and {more} more")
            items.append(
                layout.text(
                    f"**🛡️ Protected ({len(self.protected)})**\n" + "\n".join(lines)
                )
            )
        # Choosing a target changes the card, so the menu goes inside it.
        self.menu = self._target_menu()
        items += [
            layout.row(self.menu),
            layout.small(
                f"{embeds.plural(len(self.targets), 'player')} you can rob "
                "• richest first"
            ),
        ]
        self.add_item(layout.card(*items))

    def _target_menu(self) -> discord.ui.Select:
        options = []
        for target in self.targets:
            member = self._member(target.user_id)
            if member is not None:
                options.append(
                    discord.SelectOption(
                        label=member.display_name[:100],
                        value=str(target.user_id),
                        description=target_label(target)[:100],
                    )
                )
        menu = discord.ui.Select(
            placeholder="🎯 Choose a target…",
            options=options or [discord.SelectOption(label="Nobody", value="0")],
            disabled=self.blocked is not None or not options,
        )
        menu.callback = self._choose
        return menu

    def _draw_preview(self) -> None:
        target = self.chosen
        member = self._member(target.user_id)
        name = member.mention if member else f"<@{target.user_id}>"
        low, high = target.usual
        self.add_item(
            layout.card(
                layout.heading("Steal from them?"),
                layout.text(
                    f"{Icon.STEAL} {name} has **{money(target.wallet)}** "
                    "in their wallet."
                ),
                layout.text(
                    f"**🎯 Chance** {target.chance:.0%}\n"
                    f"**💰 If it works** usually {money(low)}–{money(high)}, "
                    f"up to {money(target.most)}\n"
                    f"**🚨 If you're caught** you pay them "
                    f"{rules.FAIL_PENALTY:g}× what you tried for, "
                    f"up to {money(target.risk)}"
                ),
                color=Color.WARNING,
            )
        )
        self.add_item(
            layout.row(
                layout.button(
                    "Steal",
                    self._steal,
                    emoji=Icon.STEAL,
                    style=discord.ButtonStyle.danger,
                ),
                layout.button("Back", self._back),
            )
        )

    # ---------------- Actions ----------------

    async def _choose(self, interaction: discord.Interaction) -> None:
        user_id = int(self.menu.values[0])
        self.notice = None  # the last steal's result is old news
        self.chosen = next((t for t in self.targets if t.user_id == user_id), None)
        await self.show(interaction)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.chosen = None
        await self.show(interaction)

    async def _steal(self, interaction: discord.Interaction) -> None:
        target, self.chosen = self.chosen, None  # a second click can't steal again
        if target is None:
            await self.show(interaction)
            return
        member = self._member(target.user_id)
        notice = None
        outcome = None
        if member is None:
            notice = "❌ They're no longer in this server."
        elif self.busy(self.thief.id) or self.busy(target.user_id):
            notice = "❌ One of you is in a Blackjack game right now."
        else:
            try:
                outcome = await self.service.steal(self.thief.id, target.user_id)
            except EconomyError as e:
                text = await explain(self.service.repo.economy, self.thief.id, e)
                notice = f"❌ {text}"
        if outcome is not None:
            logger.info(
                f"[STEAL] {self.thief.id} -> {target.user_id}: "
                f"{'won' if outcome.success else 'caught'} {outcome.amount}"
            )
            notice = (
                f"✅ You stole **{money(outcome.amount)}** from {member.mention}!"
                if outcome.success
                else f"🚨 Caught! You paid {member.mention} **{money(outcome.amount)}**."
            )
        self.notice = notice
        await self.refresh()
        await self.show(interaction)
        if outcome is not None:
            view = ProtectedButton(self.service)
            view.message = await interaction.followup.send(
                embed=steal_embed(self.thief, member, outcome), view=view, wait=True
            )
