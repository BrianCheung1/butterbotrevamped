"""The /shop screen: a category dropdown, each item's status, and buying in place."""

from collections.abc import Callable

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Icon, error_embed, money
from butterbot.core.logger import setup_logger
from butterbot.features.economy import rules as economy_rules
from butterbot.features.economy import titles
from butterbot.features.economy.errors import EconomyError
from butterbot.features.work import rules
from butterbot.features.work.rules import ItemStatus, ShopState
from butterbot.features.work.service import Purchase, WorkService
from butterbot.features.work.views import equip_embed, purchase_embed

logger = setup_logger("Shop")

TIMEOUT = 180


def _skill(stat: str) -> str:
    return stat.replace("_level", "").capitalize()


def status_text(key: str, state: ShopState) -> str:
    status = rules.item_status(key, state)
    if titles.from_shop_key(key) is not None:
        if status is ItemStatus.EQUIPPED:
            return "✅ Shown next to your name"
        if status is ItemStatus.OWNED:
            return "🎒 Owned • show it with `/title`"
    if status is ItemStatus.EQUIPPED:
        return "✅ Equipped"
    if status is ItemStatus.OWNED:
        return "🎒 Owned • `/equip` it"
    if status is ItemStatus.LOCKED:
        stat, level = rules.required_level(key)
        return f"🔒 {_skill(stat)} level {level}"
    if status is ItemStatus.MAXED:
        return "✅ As big as it gets"
    price = money(rules.price_of(key, state))
    if status is ItemStatus.TOO_POOR:
        return f"💸 {price} (you have {money(state.wallet)})"
    return f"{Icon.SHOP} **{price}**"


def bank_upgrade_text(level: int) -> str:
    """The bank now, the next level, and what the upgrade earns back."""
    now = economy_rules.bank_cap(level)
    text = f"Your bank is level **{level}**: {money(now)} of space.\n"
    if level >= economy_rules.MAX_BANK_LEVEL:
        return text
    after = economy_rules.bank_cap(level + 1)
    extra = economy_rules.interest(after) - economy_rules.interest(now)
    return text + (
        f"Level {level + 1}: **{money(after)}** of space. When full it earns "
        f"**{money(extra)}** more interest a day, so the upgrade pays for itself "
        f"in **{economy_rules.upgrade_payback_days()} days**.\n"
    )


def shop_embed(
    state: ShopState, category: str, user: discord.abc.User | None = None
) -> discord.Embed:
    emoji, title, summary = rules.SHOP_CATEGORIES[category]
    lines = [f"{summary}\n"]
    if category == "bank":
        lines.append(bank_upgrade_text(state.bank_level))
    for key, data in rules.items_in(category):
        lines.append(
            f"**{data['name']}** • {data['description']}\n{status_text(key, state)}"
        )
    embed = embeds.info(
        f"{Icon.SHOP} Shop • {emoji} {title}",
        description="\n".join(lines),
        user=user,
    )
    levels = " • ".join(
        f"{_skill(stat)} {level}" for stat, level in state.levels.items()
    )
    embed.set_footer(text=f"Wallet {money(state.wallet)} • {levels}")
    return embed


def buyable(state: ShopState, category: str) -> list[tuple[str, dict]]:
    return [
        (key, data)
        for key, data in rules.items_in(category)
        if rules.item_status(key, state) is ItemStatus.BUY
    ]


class EquipNowView(discord.ui.View):
    """Shown under a tool purchase: equip it without typing /equip."""

    def __init__(self, service: WorkService, user_id: int, key: str) -> None:
        super().__init__(timeout=TIMEOUT)
        self.service, self.user_id, self.key = service, user_id, key
        self.message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.user_id:
            return True
        await interaction.response.send_message(
            embed=error_embed("This is someone else's purchase."), ephemeral=True
        )
        return False

    @discord.ui.button(label="Equip now", emoji="🛠️", style=discord.ButtonStyle.success)
    async def equip_now(self, interaction: discord.Interaction, button) -> None:
        try:
            key = await self.service.equip(self.user_id, self.key)
        except EconomyError as e:
            await interaction.response.send_message(
                embed=error_embed(e.message), ephemeral=True
            )
            return
        button.disabled = True
        button.label = "Equipped"
        await interaction.response.edit_message(view=self)
        await interaction.followup.send(embed=equip_embed(key), ephemeral=True)
        self.stop()

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


class ShopView(discord.ui.View):
    def __init__(
        self,
        service: WorkService,
        user: discord.abc.User,
        state: ShopState,
        category: str = "pickaxe",
        busy: Callable[[int], str | None] | None = None,
    ) -> None:
        super().__init__(timeout=TIMEOUT)
        self.service, self.user, self.state = service, user, state
        self.category = category
        # Returns why the player can't buy right now (e.g. mid-blackjack), or None.
        self.busy = busy or (lambda _user_id: None)
        self.pending: str | None = None  # an item waiting for Confirm
        self.message: discord.Message | None = None
        self._build()

    def embed(self) -> discord.Embed:
        return shop_embed(self.state, self.category, self.user)

    # ---------------- Layout ----------------

    def _build(self) -> None:
        self.clear_items()
        if self.pending:
            self._build_confirm()
            return
        categories = discord.ui.Select(
            placeholder="Choose a category",
            options=[
                discord.SelectOption(
                    label=title,
                    value=key,
                    emoji=emoji,
                    description=summary,
                    default=key == self.category,
                )
                for key, (emoji, title, summary) in rules.SHOP_CATEGORIES.items()
            ],
            row=0,
        )
        categories.callback = self._pick_category
        self.add_item(categories)

        items = buyable(self.state, self.category)
        if items:
            buy = discord.ui.Select(
                placeholder="Buy an item…",
                options=[
                    discord.SelectOption(
                        label=data["name"],
                        value=key,
                        description=f"{money(rules.price_of(key, self.state))} • "
                        f"{data['description']}"[:100],
                    )
                    for key, data in items
                ],
                row=1,
            )
            buy.callback = self._pick_item
        else:
            buy = discord.ui.Select(
                placeholder="Nothing here you can buy right now",
                options=[discord.SelectOption(label="Nothing to buy", value="none")],
                disabled=True,
                row=1,
            )
        self.add_item(buy)

    def _build_confirm(self) -> None:
        confirm = discord.ui.Button(
            label="Confirm", emoji="✅", style=discord.ButtonStyle.success
        )
        cancel = discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)
        confirm.callback = self._confirm
        cancel.callback = self._cancel
        self.add_item(confirm)
        self.add_item(cancel)

    # ---------------- Callbacks ----------------

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.user.id:
            return True
        await interaction.response.send_message(
            embed=error_embed("Run `/shop` to open your own shop."), ephemeral=True
        )
        return False

    async def _pick_category(self, interaction: discord.Interaction) -> None:
        self.category = interaction.data["values"][0]
        self._build()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    async def _pick_item(self, interaction: discord.Interaction) -> None:
        key = interaction.data["values"][0]
        if rules.price_of(key, self.state) > rules.CONFIRM_ABOVE:
            self.pending = key
            self._build()
            name = rules.item(key)["name"]
            price = money(rules.price_of(key, self.state))
            embed = self.embed()
            embed.description = (
                f"🛒 **Buy {name} for {price}?** Press Confirm or Cancel.\n\n"
                + (embed.description or "")
            )
            await interaction.response.edit_message(
                content=None, embed=embed, view=self
            )
            return
        await self._buy(interaction, key)

    async def _confirm(self, interaction: discord.Interaction) -> None:
        key, self.pending = self.pending, None
        await self._buy(interaction, key)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        self.pending = None
        self._build()
        await interaction.response.edit_message(
            content=None, embed=self.embed(), view=self
        )

    async def _buy(self, interaction: discord.Interaction, key: str) -> None:
        reason = self.busy(self.user.id)
        try:
            if reason:
                raise EconomyError(reason)
            bought = await self.service.buy(self.user.id, key)
        except EconomyError as e:
            self._build()
            await interaction.response.edit_message(
                content=None, embed=self.embed(), view=self
            )
            await interaction.followup.send(
                embed=error_embed(e.message), ephemeral=True
            )
            return
        logger.info(f"[SHOP] {self.user.id} bought {key} for {bought.price}")
        await self.refresh(interaction)
        await self._announce(interaction, bought)

    async def refresh(self, interaction: discord.Interaction) -> None:
        self.state = await self.service.shop_state(self.user.id)
        self._build()
        await interaction.response.edit_message(
            content=None, embed=self.embed(), view=self
        )

    async def _announce(
        self, interaction: discord.Interaction, bought: Purchase
    ) -> None:
        embed = purchase_embed(self.user, bought, self.state.wallet)
        if rules.is_tool(bought.key):
            view = EquipNowView(self.service, self.user.id, bought.key)
            view.message = await interaction.followup.send(
                embed=embed, view=view, wait=True
            )
        else:
            await interaction.followup.send(embed=embed)

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.edit(content=None, view=None)
            except discord.HTTPException:
                pass


class EquipPickerView(discord.ui.View):
    """/equip with no name: pick from the tools you own."""

    def __init__(self, service: WorkService, user_id: int, state: ShopState) -> None:
        super().__init__(timeout=TIMEOUT)
        self.service, self.user_id = service, user_id
        options = []
        for key in sorted(state.owned):
            stat, level = rules.required_level(key) or ("", 0)
            locked = stat and state.levels.get(stat, 0) < level
            bonus = rules.tool_bonus(key)
            options.append(
                discord.SelectOption(
                    label=rules.tool_display_name(key),
                    value=key,
                    emoji="🔒" if locked else "🛠️",
                    description=(
                        f"Needs {_skill(stat)} level {level}"
                        if locked
                        else f"+{bonus:.0%} {_skill(stat).lower()} pay"
                    ),
                )
            )
        select = discord.ui.Select(
            placeholder="Choose a tool to equip", options=options
        )
        select.callback = self._pick
        self.add_item(select)

    async def _pick(self, interaction: discord.Interaction) -> None:
        try:
            key = await self.service.equip(self.user_id, interaction.data["values"][0])
        except EconomyError as e:
            await interaction.response.send_message(
                embed=error_embed(e.message), ephemeral=True
            )
            return
        self.stop()
        await interaction.response.edit_message(embed=equip_embed(key), view=None)
