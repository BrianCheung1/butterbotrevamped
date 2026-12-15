"""The /shop screen (V2): each item with its status and a Buy button beside it."""

from collections.abc import Callable

import discord

from butterbot.core import layout
from butterbot.core.embeds import Icon, money
from butterbot.core.layout import OwnedLayout
from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.core.views import OwnedView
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


LOCKED_LABEL = {
    ItemStatus.EQUIPPED: "Equipped",
    ItemStatus.OWNED: "Owned",
    ItemStatus.LOCKED: "Locked",
    ItemStatus.MAXED: "Maxed",
    ItemStatus.TOO_POOR: "Buy",
}


def item_line(key: str, data: dict, state: ShopState) -> str:
    return f"**{data['name']}** • {data['description']}\n{status_text(key, state)}"


def footer(state: ShopState, user: discord.abc.User | None) -> str:
    levels = " • ".join(
        f"{_skill(stat)} {level}" for stat, level in state.levels.items()
    )
    who = f"{user.display_name} • " if getattr(user, "display_name", None) else ""
    return f"{who}Wallet {money(state.wallet)} • {levels}"


class EquipNowView(OwnedView):
    """Shown under a tool purchase: equip it without typing /equip."""

    remove_on_timeout = True

    def __init__(self, service: WorkService, user_id: int, key: str) -> None:
        super().__init__(user_id, timeout=TIMEOUT)
        self.service, self.user_id, self.key = service, user_id, key
        self.message: discord.Message | None = None

    @discord.ui.button(label="Equip now", emoji="🛠️", style=discord.ButtonStyle.success)
    async def equip_now(self, interaction: discord.Interaction, button) -> None:
        try:
            key = await self.service.equip(self.user_id, self.key)
        except EconomyError as e:
            await refuse(interaction, e.message)
            return
        button.disabled = True
        button.label = "Equipped"
        await interaction.response.edit_message(view=self)
        await interaction.followup.send(embed=equip_embed(key), ephemeral=True)
        self.stop()


class ShopView(OwnedLayout):
    """/shop (a V2 screen): a category's items, each with a Buy button beside
    it, and a menu to switch category. A big purchase waits for Confirm."""

    def __init__(
        self,
        service: WorkService,
        user: discord.abc.User,
        state: ShopState,
        category: str = "pickaxe",
        busy: Callable[[int], str | None] | None = None,
    ) -> None:
        super().__init__(
            user.id, hint="Run `/shop` to open your own shop.", timeout=TIMEOUT
        )
        self.service, self.user, self.state = service, user, state
        self.category = category
        # Returns why the player can't buy right now (e.g. mid-blackjack), or None.
        self.busy = busy or (lambda _user_id: None)
        self.pending: str | None = None  # an item waiting for Confirm
        self.buttons: dict[str, discord.ui.Button] = {}  # each item's, by key

    # ---------------- Layout ----------------

    def draw(self) -> None:
        emoji, title, summary = rules.SHOP_CATEGORIES[self.category]
        top = [layout.heading(f"{Icon.SHOP} Shop • {emoji} {title}")]
        if self.pending:
            name = rules.item(self.pending)["name"]
            price = money(rules.price_of(self.pending, self.state))
            top.append(
                layout.text(f"🛒 **Buy {name} for {price}?** Press Confirm or Cancel.")
            )
        about = summary
        if self.category == "bank":
            about += "\n" + bank_upgrade_text(self.state.bank_level).strip()
        self.buttons = {}
        rows = []
        for key, data in rules.items_in(self.category):
            button = self._item_button(key)
            self.buttons[key] = button
            rows.append(
                discord.ui.Section(
                    layout.text(item_line(key, data, self.state)), accessory=button
                )
            )
        self.add_item(
            layout.card(
                *top,
                layout.text(about),
                layout.divider(),
                *rows,
                layout.divider(),
                layout.small(footer(self.state, self.user)),
                self._confirm_row() if self.pending else self._category_row(),
            )
        )

    def _item_button(self, key: str) -> discord.ui.Button:
        status = rules.item_status(key, self.state)
        if status is ItemStatus.BUY:
            button = discord.ui.Button(label="Buy", style=discord.ButtonStyle.success)
            button.disabled = self.pending is not None
            button.callback = self._buyer(key)
            return button
        return discord.ui.Button(
            label=LOCKED_LABEL[status],
            style=discord.ButtonStyle.secondary,
            disabled=True,
        )

    def _category_row(self) -> discord.ui.ActionRow:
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
        )
        categories.callback = self._pick_category
        return layout.row(categories)

    def _confirm_row(self) -> discord.ui.ActionRow:
        confirm = discord.ui.Button(
            label="Confirm", emoji="✅", style=discord.ButtonStyle.success
        )
        cancel = discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)
        confirm.callback = self._confirm
        cancel.callback = self._cancel
        return layout.row(confirm, cancel)

    # ---------------- Callbacks ----------------

    async def _pick_category(self, interaction: discord.Interaction) -> None:
        self.category = interaction.data["values"][0]
        await self.show(interaction)

    def _buyer(self, key: str):
        async def buy(interaction: discord.Interaction) -> None:
            if rules.price_of(key, self.state) > rules.CONFIRM_ABOVE:
                self.pending = key
                await self.show(interaction)
                return
            await self._buy(interaction, key)

        return buy

    async def _confirm(self, interaction: discord.Interaction) -> None:
        key, self.pending = self.pending, None
        await self._buy(interaction, key)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        self.pending = None
        await self.show(interaction)

    async def _buy(self, interaction: discord.Interaction, key: str) -> None:
        reason = self.busy(self.user.id)
        try:
            if reason:
                raise EconomyError(reason)
            bought = await self.service.buy(self.user.id, key)
        except EconomyError as e:
            await self.show(interaction)
            await refuse(interaction, e.message)
            return
        logger.info(f"[SHOP] {self.user.id} bought {key} for {bought.price}")
        self.state = await self.service.shop_state(self.user.id)
        await self.show(interaction)
        await self._announce(interaction, bought)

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
            await refuse(interaction, e.message)
            return
        self.stop()
        await interaction.response.edit_message(embed=equip_embed(key), view=None)
