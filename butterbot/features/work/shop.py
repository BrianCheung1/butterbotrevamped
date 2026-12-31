"""The /shop screen (V2): each item with its status and a Buy button beside it."""

from collections.abc import Callable
from functools import partial

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Color, Icon, money
from butterbot.core.layout import OwnedLayout
from butterbot.core.logger import setup_logger
from butterbot.core.notice import Notice
from butterbot.core.replies import refuse
from butterbot.core.views import OwnedView, tab_button
from butterbot.features.economy import rules as economy_rules
from butterbot.features.economy import titles
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.views import TitleChooser
from butterbot.features.work import rules
from butterbot.features.work.rules import ItemStatus, ShopState
from butterbot.features.work.service import Purchase, WorkService
from butterbot.features.work.views import (
    equip_embed,
    equipped_text,
    purchase_embed,
    tool_kind,
)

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
            return "🎒 Owned • show it with `/equip` → Title"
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
    text = f"Your bank is level **{level}**: {money(now)} of space."
    if level >= economy_rules.MAX_BANK_LEVEL:
        return text
    after = economy_rules.bank_cap(level + 1)
    extra = economy_rules.interest(after) - economy_rules.interest(now)
    days = economy_rules.upgrade_payback(level)
    text += f"\nLevel {level + 1}: **{money(after)}** of space."
    if days is None:
        return text + (
            f" Interest tops out at **{money(economy_rules.INTEREST_CAP)}** a night, "
            "so the extra space only keeps more money safe."
        )
    return text + (
        f" When full it earns **{money(extra)}** more interest a night, so the "
        f"upgrade pays for itself in **{embeds.plural(days, 'day')}**."
    )


BUTTON_LABEL = {  # an item you can't buy right now
    ItemStatus.EQUIPPED: "Equipped",
    ItemStatus.OWNED: "Owned",
    ItemStatus.LOCKED: "Locked",
    ItemStatus.MAXED: "Maxed",
    ItemStatus.TOO_POOR: "Buy",
}


def item_line(key: str, data: dict, state: ShopState) -> str:
    return f"**{data['name']}** • {data['description']}\n{status_text(key, state)}"


OVERVIEW = "overview"  # the shop's first page: every category at a glance


def category_summary(category: str, state: ShopState) -> str:
    """What a category holds for this player: how many they can buy, own, or
    have yet to unlock."""
    counts = {}
    for key, _ in rules.items_in(category):
        status = rules.item_status(key, state)
        if status is ItemStatus.EQUIPPED:
            status = ItemStatus.OWNED
        counts[status] = counts.get(status, 0) + 1
    parts = [
        f"{counts[status]} {word}"
        for status, word in (
            (ItemStatus.BUY, "to buy"),
            (ItemStatus.TOO_POOR, "too expensive"),
            (ItemStatus.OWNED, "owned"),
            (ItemStatus.LOCKED, "locked"),
            (ItemStatus.MAXED, "maxed"),
        )
        if counts.get(status)
    ]
    return " • ".join(parts)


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
        category: str = OVERVIEW,
        busy: Callable[[int], str | None] | None = None,
    ) -> None:
        super().__init__(
            user.id,
            hint="Run `/shop` to open your own shop.",
            timeout=TIMEOUT,  # it moves money from prices read when it opened
        )
        self.service, self.user, self.state = service, user, state
        self.category = category
        # Returns why the player can't buy right now (e.g. mid-blackjack), or None.
        self.busy = busy or (lambda _user_id: None)
        self.pending: str | None = None  # an item waiting for Confirm
        self.buying = False  # a purchase in progress: a double click buys once
        self.buttons: dict[str, discord.ui.Button] = {}  # each item's, by key

    # ---------------- Layout ----------------

    def draw(self) -> None:
        if self.category == OVERVIEW:
            self._draw_overview()
            return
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
            about += "\n" + bank_upgrade_text(self.state.bank_level)
        self.buttons = {}  # each item's button, by key
        rows = []
        for key, data in rules.items_in(self.category):
            self.buttons[key] = self._item_button(key)
            rows.append(
                layout.section(item_line(key, data, self.state), self.buttons[key])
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

    def _draw_overview(self) -> None:
        self.buttons = {}
        rows = [
            layout.section(
                f"{emoji} **{title}** — {summary}\n"
                f"-# {category_summary(key, self.state)}",
                layout.button("Open", partial(self._open_category, key)),
            )
            for key, (emoji, title, summary) in rules.SHOP_CATEGORIES.items()
        ]
        self.add_item(
            layout.card(
                layout.heading(f"{Icon.SHOP} Shop"),
                layout.text("Tools pay more, a bigger bank earns more interest, "
                            "and titles show off. Open a category to buy."),
                layout.divider(),
                *rows,
                layout.divider(),
                layout.small(footer(self.state, self.user)),
                self._category_row(),
            )
        )  # fmt: skip

    async def _open_category(
        self, category: str, interaction: discord.Interaction
    ) -> None:
        self.category = category
        await self.show(interaction)

    def _item_button(self, key: str) -> discord.ui.Button:
        status = rules.item_status(key, self.state)
        if status is not ItemStatus.BUY:
            return layout.button(BUTTON_LABEL[status])
        buy = None if self.pending else partial(self._pick_item, key)
        return layout.button("Buy", buy, style=discord.ButtonStyle.success)

    def _category_row(self) -> discord.ui.ActionRow:
        categories = discord.ui.Select(
            placeholder="Choose a category",
            options=[
                discord.SelectOption(
                    label="Overview",
                    value=OVERVIEW,
                    emoji=Icon.SHOP,
                    description="Every category at a glance",
                    default=self.category == OVERVIEW,
                ),
                *(
                    discord.SelectOption(
                        label=title,
                        value=key,
                        emoji=emoji,
                        description=summary,
                        default=key == self.category,
                    )
                    for key, (emoji, title, summary) in rules.SHOP_CATEGORIES.items()
                ),
            ],
        )
        categories.callback = self._pick_category
        return layout.row(categories)

    def _confirm_row(self) -> discord.ui.ActionRow:
        return layout.row(
            layout.button(
                "Confirm", self._confirm, emoji="✅", style=discord.ButtonStyle.success
            ),
            layout.button("Cancel", self._cancel),
        )

    # ---------------- Callbacks ----------------

    async def _pick_category(self, interaction: discord.Interaction) -> None:
        self.category = interaction.data["values"][0]
        await self.show(interaction)

    async def _pick_item(self, key: str, interaction: discord.Interaction) -> None:
        if rules.price_of(key, self.state) > rules.CONFIRM_ABOVE:
            self.pending = key
            await self.show(interaction)
            return
        await self._buy(interaction, key)

    async def _confirm(self, interaction: discord.Interaction) -> None:
        key, self.pending = self.pending, None
        await self._buy(interaction, key)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        self.pending = None
        await self.show(interaction)

    async def _buy(self, interaction: discord.Interaction, key: str) -> None:
        if self.buying:
            await refuse(interaction, "Still buying your last item: one at a time.")
            return
        self.buying = True
        try:
            reason = self.busy(self.user.id)
            if reason:
                raise EconomyError(reason)
            bought = await self.service.buy(self.user.id, key)
        except EconomyError as e:
            await self.show(interaction)
            await refuse(interaction, e.message)
            return
        finally:
            self.buying = False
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


class EquipPickerView(OwnedLayout):
    """/equip with no name: a Tools tab (what's equipped, and a menu of the
    tools in your inventory) and a Title tab (the title next to your name).
    It stays open after a pick, so you can change something else."""

    def __init__(
        self,
        service: WorkService,
        user_id: int,
        state: ShopState,
        title: TitleChooser | None = None,
        tab: str = "tools",
    ) -> None:
        super().__init__(
            user_id, hint="Run `/equip` to equip your own tools.", timeout=TIMEOUT
        )
        self.service, self.user_id, self.state = service, user_id, state
        self.title, self.tab = title, tab
        self.notice: Notice | None = None

    def draw(self) -> None:
        if self.tab == "title" and self.title is not None:
            items = self.title.items(self._pick_title)
            if self.notice:
                items.append(layout.text(self.notice.text))
            items.append(
                layout.small(
                    "Titles show next to your name on /balance and the leaderboards."
                )
            )
            color = self.notice.color if self.notice else Color.INFO
            self.add_item(layout.card(*items, color=color))
        else:
            self._draw_tools()
        if self.title is not None:
            self.add_item(
                layout.row(
                    tab_button("Tools", "🛠️", self.tab == "tools", self._tab("tools")),
                    tab_button("Title", "🏷️", self.tab == "title", self._tab("title")),
                )
            )

    def _tab(self, tab: str):
        async def switch(interaction: discord.Interaction) -> None:
            self.tab, self.notice = tab, None
            await self.show(interaction)

        return switch

    async def _pick_title(self, interaction: discord.Interaction) -> None:
        self.notice = await self.title.pick(interaction.data["values"][0])
        await self.show(interaction)

    def _draw_tools(self) -> None:
        state = self.state
        equipped = "\n".join(
            f"{Icon.TOOL} {tool_kind(key).capitalize()}: **{rules.tool_display_name(key)}**"
            for key in sorted(state.equipped)
        )
        items = [
            layout.heading(f"{Icon.TOOL} Equip a tool"),
            layout.text(equipped or "Nothing equipped yet."),
        ]
        if state.owned:
            items.append(layout.row(self._menu()))
        elif state.equipped:
            items.append(layout.text("Every tool you own is equipped."))
        else:
            items.append(layout.text("You have no tools yet. Buy one in /shop."))
        if self.notice:
            items.append(layout.text(self.notice.text))
        items.append(layout.small("Buy more tools in /shop."))
        color = self.notice.color if self.notice else Color.INFO
        self.add_item(layout.card(*items, color=color))

    def _menu(self) -> discord.ui.Select:
        options = []
        for key in sorted(self.state.owned):
            stat, level = rules.required_level(key) or ("", 0)
            locked = stat and self.state.levels.get(stat, 0) < level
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
            placeholder="Choose a tool to equip", options=options[:25]
        )
        select.callback = self._pick
        return select

    async def _pick(self, interaction: discord.Interaction) -> None:
        try:
            key = await self.service.equip(self.user_id, interaction.data["values"][0])
        except EconomyError as e:
            self.notice = Notice.failure(e.message.removeprefix("❌").strip())
        else:
            self.notice = Notice.success(equipped_text(key))
        self.state = await self.service.shop_state(self.user_id)
        await self.show(interaction)
