"""The /steal panel: how stealing works, your status, who's protected, and a
menu of players you can rob right now, with a preview before each steal."""

from collections.abc import Callable
from datetime import datetime

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Icon, money, money_short
from butterbot.core.logger import setup_logger
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import explain, money_hint_for
from butterbot.features.steal import config
from butterbot.features.steal.repository import Target
from butterbot.features.steal.service import StealService
from butterbot.features.steal.views import ProtectedButton, steal_embed

logger = setup_logger("Steal")

MENU_SIZE = 25  # Discord's limit for a select menu
PROTECTED_SHOWN = 10


def _hours(delta) -> str:
    hours = delta.total_seconds() / 3600
    return f"{hours:g} hour" + ("" if hours == 1 else "s")


def how_it_works() -> str:
    low, high = config.THEFT_TIERS[0]
    top = config.THEFT_TIERS[-1][1]
    return (
        f"• Success is **{config.BASE_SUCCESS_RATE:.0%}**, rising to "
        f"**{config.BASE_SUCCESS_RATE + config.WEALTH_BONUS:.0%}** against wallets "
        f"of {money_short(config.WEALTH_FOR_FULL_BONUS)} or more.\n"
        f"• You take **{low:.0%}–{top:.0%}** of their wallet (usually "
        f"{low:.0%}–{high:.1%}). Above {money_short(config.TAPER_FROM)} only a "
        f"tenth of each extra coin counts, and the most is "
        f"{money(config.MAX_TAKE)}.\n"
        f"• Get caught and you pay them **{config.FAIL_PENALTY:g}×** what you "
        "tried to take.\n"
        f"• Both of you need **{money(config.MIN_BALANCE_TO_STEAL)}+** in your "
        f"wallet. After a try you wait {_hours(config.STEAL_COOLDOWN)}; someone "
        f"who was robbed is safe for {_hours(config.STOLEN_FROM_COOLDOWN)}.\n"
        "-# Keep money in /bank: steals only take from wallets."
    )


def target_label(target: Target) -> str:
    low, high = target.usual
    return (
        f"{target.chance:.0%} • usually {money_short(low)}–{money_short(high)} "
        f"• risk up to {money_short(target.risk)}"
    )


class StealPanel(discord.ui.View):
    """Private to the thief. The result of a steal is posted in the channel."""

    def __init__(
        self,
        service: StealService,
        guild: discord.Guild,
        thief: discord.Member,
        busy: Callable[[int], bool] = lambda user_id: False,
    ) -> None:
        super().__init__(timeout=300)
        self.service, self.guild, self.thief, self.busy = service, guild, thief, busy
        self.wallet = 0
        self.ready_at: datetime | None = None
        self.targets: list[Target] = []
        self.protected: list[tuple[discord.Member, datetime]] = []
        self.chosen: Target | None = None
        self.blocked: str | None = None  # why the thief can't steal right now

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
            if not self.busy(t.user_id)
        ][:MENU_SIZE]
        self.protected = [
            (member, ready)
            for target_id, ready in await self.service.protected()
            if (member := self._member(target_id))
        ]
        self.blocked = await self._blocked()
        self.chosen = None
        self._build()

    async def _blocked(self) -> str | None:
        if self.busy(self.thief.id):
            return "You're in a Blackjack game! Finish that first."
        if self.ready_at:
            return f"You can steal again {embeds.relative(self.ready_at)}."
        if self.wallet < config.MIN_BALANCE_TO_STEAL:
            hint = await money_hint_for(self.service.repo.economy, self.thief.id)
            return (
                f"You need {money(config.MIN_BALANCE_TO_STEAL)} in your wallet "
                f"to steal.\n{hint}"
            )
        if not self.targets:
            return "Nobody here can be robbed right now."
        return None

    # ---------------- Components ----------------

    def _build(self) -> None:
        self.clear_items()
        if self.chosen is not None:
            steal = discord.ui.Button(
                label="Steal", emoji=Icon.STEAL, style=discord.ButtonStyle.danger
            )
            steal.callback = self._steal
            cancel = discord.ui.Button(
                label="Back", style=discord.ButtonStyle.secondary
            )
            cancel.callback = self._back
            self.add_item(steal)
            self.add_item(cancel)
            return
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
        self.menu = menu
        self.add_item(menu)

    # ---------------- Embeds ----------------

    def embed(self, notice: str | None = None) -> discord.Embed:
        if self.chosen is not None:
            return self._preview()
        embed = embeds.info(
            f"{Icon.STEAL} Steal",
            description=(f"{notice}\n\n" if notice else "") + how_it_works(),
        )
        status = "✅ Ready to steal" if self.blocked is None else f"⛔ {self.blocked}"
        embed.add_field(
            name="You",
            value=f"{Icon.WALLET} {money(self.wallet)}\n{status}",
            inline=False,
        )
        if self.protected:
            shown = self.protected[:PROTECTED_SHOWN]
            lines = [
                f"{member.display_name} • safe {embeds.relative(ready)}"
                for member, ready in shown
            ]
            more = len(self.protected) - len(shown)
            if more:
                lines.append(f"…and {more} more")
            embed.add_field(
                name=f"🛡️ Protected ({len(self.protected)})",
                value="\n".join(lines),
                inline=False,
            )
        embed.set_footer(
            text=f"{len(self.targets)} player(s) you can rob • richest first"
        )
        return embed

    def _preview(self) -> discord.Embed:
        target = self.chosen
        member = self._member(target.user_id)
        name = member.mention if member else f"<@{target.user_id}>"
        low, high = target.usual
        embed = embeds.warning(
            "Steal from them?",
            description=f"{Icon.STEAL} {name} has **{money(target.wallet)}** in their wallet.",
        )
        embed.add_field(name="🎯 Chance", value=f"**{target.chance:.0%}**")
        embed.add_field(
            name="💰 If it works",
            value=f"Usually {money(low)}–{money(high)}\nUp to {money(target.most)}",
        )
        embed.add_field(
            name="🚨 If you're caught",
            value=(
                f"You pay them {config.FAIL_PENALTY:g}× what you tried for\n"
                f"Up to {money(target.risk)}"
            ),
        )
        return embed

    # ---------------- Actions ----------------

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.thief.id

    async def _choose(self, interaction: discord.Interaction) -> None:
        user_id = int(self.menu.values[0])
        self.chosen = next((t for t in self.targets if t.user_id == user_id), None)
        self._build()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.chosen = None
        self._build()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    async def _steal(self, interaction: discord.Interaction) -> None:
        target = self.chosen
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
        await self.refresh()
        await interaction.response.edit_message(embed=self.embed(notice), view=self)
        if outcome is not None:
            view = ProtectedButton(self.service)
            view.message = await interaction.followup.send(
                embed=steal_embed(self.thief, member, outcome), view=view, wait=True
            )

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True
