"""/player screens: the tabs, the Fix forms, confirming and undoing.

The panel is one private message. Its buttons change with what it shows: the
tabs, or a fix waiting to be confirmed.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime

import discord

from butterbot.core import embeds, layout
from butterbot.core.clock import utcnow
from butterbot.core.embeds import Color, Icon, money, signed
from butterbot.core.notice import Notice
from butterbot.core.views import tab_button
from butterbot.features.economy import ledger, titles
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.ledger import BANK, WALLET
from butterbot.features.economy.repository import LedgerEntry
from butterbot.features.economy.views import FORM_TIMEOUT
from butterbot.features.player import rules
from butterbot.features.player.repository import PlayerState
from butterbot.features.player.service import (
    Fix,
    PlayerService,
    Undo,
    fixable_items,
    item_name,
)
from butterbot.features.stats.views import Page, page_items
from butterbot.features.steal import rules as steal_rules
from butterbot.features.work import rules as work_rules

TABS = {
    "overview": ("Overview", "👤"),
    "money": ("Money", "💸"),
    "work": ("Work", "⛏️"),
    "games": ("Games", "🎲"),
    "fix": ("Fix", "🛠️"),
}


# ---------------- Cards (the log and the DM stay embeds) ----------------


def _level_line(state: PlayerState, kind: str, slot: str) -> str:
    work = state.work[kind]
    start = work_rules.xp_for_level(work.level)
    span = max(work_rules.next_level_xp(work.level) - start, 1)
    done = (work.xp - start) / span
    tool = state.equipped.get(slot)
    held = work_rules.tool_display_name(tool) if tool else "no tool"
    return (
        f"Level {work.level}, {max(done, 0):.0%} of the way to {work.level + 1}"
        f" • {held}"
    )


def _steal_line(state: PlayerState, now: datetime) -> str:
    parts = []
    if state.last_stole and state.last_stole + steal_rules.STEAL_COOLDOWN > now:
        parts.append(
            f"can steal {embeds.relative(state.last_stole + steal_rules.STEAL_COOLDOWN)}"
        )
    if state.last_stolen and (
        state.last_stolen + steal_rules.STOLEN_FROM_COOLDOWN > now
    ):
        until = state.last_stolen + steal_rules.STOLEN_FROM_COOLDOWN
        parts.append(f"protected until {embeds.relative(until)}")
    return " • ".join(parts) or "No cooldowns"


def _avatar(user: discord.abc.User) -> str | None:
    return getattr(getattr(user, "display_avatar", None), "url", None)


def overview_items(
    user: discord.abc.User, state: PlayerState, now: datetime | None = None
) -> list[discord.ui.Item]:
    now = now or utcnow()
    head = f"## 👤 {user.display_name}\n-# Player\n{user.mention} • `{user.id}`"
    picture = _avatar(user)
    daily = f"{state.streak}-day streak (best {state.best_streak})"
    if state.last_daily:
        daily += f" • claimed {embeds.relative(state.last_daily)}"
    lines = [
        f"{Icon.WALLET} **Wallet** {money(state.wallet)}",
        f"{Icon.BANK} **Bank** {money(state.bank.balance)} / "
        f"{money(state.bank.cap)} (level {state.bank.level})",
        f"{Icon.STREAK} **Daily** {daily}",
        f"⛏️ **Mining** {_level_line(state, 'mining', 'pickaxe')}",
        f"🎣 **Fishing** {_level_line(state, 'fishing', 'fishingrod')}",
    ]
    if state.titles:
        shown = titles.title(state.shown_title)
        lines.append(
            f"🏷️ **Titles** {shown.label if shown else 'None shown'} "
            f"(owns {len(state.titles)})"
        )
    lines += [
        f"🎟️ **Lottery** {embeds.plural(state.tickets_today, 'ticket')} tonight, "
        f"{state.free_today} free • {state.saved_tickets} saved",
        f"🕵️ **Steal** {_steal_line(state, now)}",
    ]
    items = [
        layout.top(head, picture, f"{user.display_name}'s avatar"),
        layout.text("\n".join(lines)),
    ]
    bets = [
        f"⚠️ **Open bet** {money(bet.amount)} on {bet.game}"
        + (f", placed {embeds.relative(bet.placed_at)}" if bet.placed_at else "")
        for bet in state.open_bets
    ]
    if bets:
        items.append(layout.text("\n".join(bets)))
    return items


def entry_line(entry: LedgerEntry) -> str:
    label = ledger.label(entry.reason)
    if entry.count > 1:
        label += f" ×{entry.count}"
    detail = []
    if entry.note and entry.reason != ledger.Reason.LOTTERY_TICKETS:
        detail.append(
            item_name(entry.note) if entry.reason == ledger.Reason.TOOL else entry.note
        )
    elif entry.note:
        detail.append(embeds.plural(int(entry.note), "ticket"))
    if entry.other_id:
        detail.append(f"<@{entry.other_id}>")
    where = " 🏦" if entry.account == BANK else ""
    when = embeds.relative(datetime.fromisoformat(entry.at + "+00:00"))
    extra = f" ({', '.join(detail)})" if detail else ""
    return (
        f"{when} {label}{extra}{where} **{signed(entry.change)}** → "
        f"{money(entry.balance)}"
    )


MONEY_TEXT = 3300  # the ledger lines' share of the 4000 on one message


def money_items(
    user: discord.abc.User, entries: list[LedgerEntry]
) -> list[discord.ui.Item]:
    lines, size = [], 0
    for entry in entries:
        line = entry_line(entry)
        if size + len(line) > MONEY_TEXT:
            break
        lines.append(line)
        size += len(line) + 1
    return [
        layout.text(f"## 💸 {user.display_name}\n-# Money"),
        layout.text("\n".join(lines) or "No money has moved since the ledger began."),
        layout.small(
            "Newest first • 🏦 is the bank, the rest the wallet • Kept 90 days"
        ),
    ]


def fix_items(fix: Fix, user: discord.abc.User, notify: bool) -> list[discord.ui.Item]:
    return [
        layout.heading(f"🛠️ {fix.title}?"),
        layout.text(f"For {user.mention}"),
        layout.text(f"**Before** {fix.before}\n**After** {fix.after}"),
        layout.text(f"**Reason**\n{embeds.clip(fix.reason)}"),
        layout.small(
            "The player will get a DM about it"
            if notify
            else "The player won't be told"
        ),
    ]


def fix_help_items(user: discord.abc.User) -> list[discord.ui.Item]:
    return [
        layout.text(f"## 🛠️ {user.display_name}\n-# Fix"),
        layout.text(
            "Pick what to change. Each fix asks for a reason, shows the change "
            "before it's made, is posted to the error log channel, and (most) "
            "can be undone for 10 minutes."
        ),
        layout.small("Money: `+5k` adds, `-5k` takes, `1m` sets."),
    ]


def log_embed(fix: Fix, user: discord.abc.User, undone: bool = False) -> discord.Embed:
    """The change log, posted to the error log channel."""
    embed = embeds.make(
        f"↩️ Undone: {fix.title}" if undone else f"🛠️ Player fix: {fix.title}",
        color=Color.INFO if undone else Color.WARNING,
    )
    embed.add_field(name="Player", value=f"{user.mention} `{user.id}`")
    embed.add_field(name="By", value=f"<@{fix.by}>")
    embed.add_field(
        name="Change",
        value=f"{fix.after} → {fix.before}"
        if undone
        else f"{fix.before} → {fix.after}",
        inline=False,
    )
    embed.add_field(name="Reason", value=embeds.clip(fix.reason), inline=False)
    return embed


def notify_embed(fix: Fix) -> discord.Embed:
    """The DM a player gets when the owner chooses to tell them."""
    embed = embeds.info(
        "🛠️ Your account was adjusted",
        description=f"**{fix.title}:** {fix.before} → {fix.after}",
    )
    embed.add_field(name="Why", value=embeds.clip(fix.reason), inline=False)
    return embed


# ---------------- Forms ----------------


Field = Callable[[], Awaitable[discord.ui.Label]]  # raises BadInput: nothing to pick


class FixModal(discord.ui.Modal):
    """The fix's own field (a typed value or a menu, if it has one), a reason,
    and whether to DM the player."""

    def __init__(
        self,
        panel: "PlayerPanel",
        title: str,
        build: Callable[[str, str], Awaitable[Fix]],
        field: discord.ui.Label | None = None,
    ) -> None:
        super().__init__(title=title, timeout=FORM_TIMEOUT)
        self.panel, self.build = panel, build
        self.answer = field.component if field else None
        if field:
            self.add_item(field)
        self.reason = discord.ui.TextInput(
            style=discord.TextStyle.paragraph, max_length=300
        )
        self.add_item(
            discord.ui.Label(
                text="Reason",
                description="Goes in the change log (and the DM, if one is sent)",
                component=self.reason,
            )
        )
        self.notify = discord.ui.Checkbox()
        self.add_item(
            discord.ui.Label(
                text="DM the player about it",
                description="Unticked, they aren't told",
                component=self.notify,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if isinstance(self.answer, discord.ui.Select):
            value = self.answer.values[0]
        else:
            value = self.answer.value if self.answer else ""
        await self.panel.preview(
            interaction,
            lambda: self.build(value, self.reason.value),
            notify=self.notify.value,
        )


def typed(label: str, hint: str) -> Field:
    async def make() -> discord.ui.Label:
        box = discord.ui.TextInput(placeholder=hint, max_length=30)
        return discord.ui.Label(text=label, component=box)

    return make


def menu(
    label: str,
    about: str,
    options: Callable[[PlayerState], list[discord.SelectOption]],
    empty: str = "",
) -> Callable[["PlayerPanel"], Field]:
    """A menu built from the player's state when the form opens. With nothing
    to offer it raises BadInput(empty), shown on the panel."""

    def field(panel: "PlayerPanel") -> Field:
        async def make() -> discord.ui.Label:
            offered = options(await panel.service.state(panel.target.id))
            if not offered:
                raise rules.BadInput(empty)
            picker = discord.ui.Select(options=offered)
            return discord.ui.Label(text=label, description=about, component=picker)

        return make

    return field


def item_options(state: PlayerState) -> list[discord.SelectOption]:
    owned = set(state.tools) | {titles.PREFIX + t for t in state.titles}
    return [
        discord.SelectOption(
            label=item_name(key)[:100],
            value=key,
            description="Owned: pick to take it away"
            if key in owned
            else "Not owned: pick to give it",
            emoji="✅" if key in owned else "➕",
        )
        for key in fixable_items()[:25]
    ]


def bet_options(state: PlayerState) -> list[discord.SelectOption]:
    return [
        discord.SelectOption(
            label=f"{money(bet.amount)} on {bet.game}"[:100], value=str(bet.id)
        )
        for bet in state.open_bets[:25]
    ]


ITEMS = menu("Item", "Give one they don't own, or take one away", item_options)
BETS = menu(
    "Bet", "Its money goes back to their wallet", bet_options, "They have no open bets."
)


class PlayerPanel(layout.OwnedLayout):
    """The owner's private panel for one player: tabs under the card, the Fix
    tab's buttons inside it, a fix waiting for Confirm, and Undo for a while
    after one."""

    def __init__(
        self,
        service: PlayerService,
        target: discord.User,
        owner_id: int,
        pages: dict[str, Callable[[], Awaitable[list[Page]]]],
        post_log: Callable[[discord.Embed], Awaitable[None]],
        origin: discord.Interaction,
    ) -> None:
        super().__init__(
            owner_id,
            hint="Only the bot owner uses /player.",
            timeout=900,
            origin=origin,
        )
        self.service, self.target = service, target
        self.pages, self.post_log = pages, post_log  # work and games come from /stats
        self.tab = "overview"
        self.notice: Notice | None = None
        self.pending: Fix | None = None  # a fix waiting for Confirm
        self.notify = False
        self.undo: tuple[Fix, Undo, datetime] | None = None
        self.body: list[discord.ui.Item] = []  # the open tab, read by load()
        self.subpages: list[Page] = []  # a /stats tab's pages
        self.subpage = 0

    # ---- drawing ----

    async def load(self) -> None:
        """Read what the open tab shows (draw can't wait for the database)."""
        self.subpages = []
        if self.tab == "overview":
            state = await self.service.state(self.target.id)
            self.body = overview_items(self.target, state)
        elif self.tab == "money":
            history = await self.service.history(self.target.id)
            self.body = money_items(self.target, history)
        elif self.tab == "fix":
            self.body = fix_help_items(self.target)
        else:
            self.subpages = await self.pages[self.tab]()
            self.subpage = min(self.subpage, len(self.subpages) - 1)

    def draw(self) -> None:
        if self.pending:
            self.add_item(
                layout.card(
                    *fix_items(self.pending, self.target, self.notify),
                    color=Color.WARNING,
                )
            )
            self.add_item(
                layout.row(
                    layout.button(
                        "Confirm",
                        self._confirm,
                        emoji="✅",
                        style=discord.ButtonStyle.success,
                    ),
                    layout.button("Cancel", self._cancel),
                )
            )
            return
        items: list[discord.ui.Item] = []
        if self.notice:
            items.append(layout.text(self.notice.text))
        if self.subpages:
            items += page_items(self.target, self.subpages[self.subpage])
            if len(self.subpages) > 1:
                # The menu picks what the card shows: inside it.
                items.append(layout.row(self._subpage_menu()))
        else:
            items += self.body
        if self.tab == "fix":
            items += self._fix_rows()
        color = self.notice.color if self.notice else Color.INFO
        self.add_item(layout.card(*items, color=color))
        self.add_item(
            layout.row(
                *(
                    tab_button(label, emoji, key == self.tab, self._tab(key))
                    for key, (label, emoji) in TABS.items()
                )
            )
        )
        if self.undo and utcnow() - self.undo[2] < rules.UNDO_FOR:
            self.add_item(
                layout.row(
                    layout.button(
                        "Undo",
                        self._undo,
                        emoji="↩️",
                        style=discord.ButtonStyle.danger,
                    )
                )
            )

    def _subpage_menu(self) -> discord.ui.Select:
        menu = discord.ui.Select(
            options=[
                discord.SelectOption(
                    label=page.name,
                    emoji=page.icon,
                    value=str(i),
                    default=i == self.subpage,
                )
                for i, page in enumerate(self.subpages)
            ]
        )

        async def picked(interaction: discord.Interaction) -> None:
            self.subpage = int(interaction.data["values"][0])
            await self.show(interaction)  # the pages are already read

        menu.callback = picked
        return menu

    async def _draw(self, interaction: discord.Interaction) -> None:
        await self.load()
        await self.show(interaction)

    def _fix_rows(self) -> list[discord.ui.ActionRow]:
        target, owner = self.target.id, self.owner_id
        amount = typed("Amount", "+5k, -5k or 1m")
        forms = [
            ("Wallet", "💰", "Adjust wallet", amount,
             lambda v, r: self.service.money(target, WALLET, v, owner, r)),
            ("Bank", "🏦", "Adjust bank", amount,
             lambda v, r: self.service.money(target, BANK, v, owner, r)),
            ("Bank level", "📈", "Set bank level", typed("Level", "1 to 30"),
             lambda v, r: self.service.bank_level(target, v, owner, r)),
            ("Streak", "🔥", "Set daily streak", typed("Days", "e.g. 12"),
             lambda v, r: self.service.streak(target, v, owner, r)),
            ("Mining level", "⛏️", "Set mining level", typed("Level", "e.g. 34"),
             lambda v, r: self.service.work_level(target, "mining", v, owner, r)),
            ("Fishing level", "🎣", "Set fishing level", typed("Level", "e.g. 12"),
             lambda v, r: self.service.work_level(target, "fishing", v, owner, r)),
            ("Cooldowns", "⏱️", "Clear steal cooldowns", None,
             lambda v, r: self.service.clear_cooldowns(target, owner, r)),
            ("Items", "🧰", "Give or take an item", ITEMS(self),
             lambda v, r: self.service.toggle_item(target, v, owner, r)),
            ("Refund bet", "↩️", "Refund a stuck bet", BETS(self),
             lambda v, r: self.service.refund_bet(target, int(v), owner, r)),
            ("Riot link", "🔗", "Link or unlink Riot account",
             typed("Riot ID", "name#tag, or - to unlink"),
             lambda v, r: self.service.riot_link(target, v, owner, r)),
        ]  # fmt: skip
        buttons = [
            layout.button(label, self._form(title, build, field), emoji=emoji)
            for label, emoji, title, field, build in forms
        ]
        return [layout.row(*buttons[i : i + 4]) for i in range(0, len(buttons), 4)]

    def _tab(self, key: str):
        async def show(interaction: discord.Interaction) -> None:
            self.tab, self.notice, self.subpage = key, None, 0
            await self._draw(interaction)

        return show

    def _form(self, title: str, build, field: Field | None):
        async def open_form(interaction: discord.Interaction) -> None:
            try:
                made = await field() if field else None
            except rules.BadInput as e:
                self.notice = Notice.failure(str(e))
                await self._draw(interaction)
                return
            await interaction.response.send_modal(FixModal(self, title, build, made))

        return open_form

    async def preview(
        self,
        interaction: discord.Interaction,
        build: Callable[[], Awaitable[Fix]],
        notify: bool = False,
    ) -> None:
        try:
            self.pending = await build()
        except rules.BadInput as e:
            self.pending, self.notice = None, Notice.failure(str(e))
            await self._draw(interaction)
            return
        self.notify, self.notice = notify, None
        await self._draw(interaction)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        self.pending, self.notice = None, None
        await self._draw(interaction)

    async def _confirm(self, interaction: discord.Interaction) -> None:
        fix, self.pending = self.pending, None
        if fix is None:
            return await self._draw(interaction)  # a double click: already made
        try:
            undo = await fix.run()
        except (rules.BadInput, EconomyError) as e:
            self.notice = Notice.failure(f"Not changed: {e}")
            await self._draw(interaction)
            return
        self.undo = (fix, undo, utcnow()) if undo else None
        await self.post_log(log_embed(fix, self.target))
        told = ""
        if self.notify:
            try:
                await self.target.send(embed=notify_embed(fix))
                told = " They were sent a DM."
            except discord.HTTPException:
                told = " Their DMs are closed, so they weren't told."
        can_undo = " Undo works for 10 minutes." if undo else ""
        self.notice = Notice.success(f"{fix.title}: done.{told}{can_undo}")
        self.tab = "overview"
        await self._draw(interaction)

    async def _undo(self, interaction: discord.Interaction) -> None:
        if self.undo is None:
            return await self._draw(interaction)  # a double click: already undone
        fix, undo, at = self.undo
        self.undo = None
        if utcnow() - at >= rules.UNDO_FOR:
            self.notice = Notice.failure("Too late to undo; make a new fix instead.")
        else:
            try:
                await undo()
            except EconomyError as e:
                self.notice = Notice.failure(f"Couldn't undo: {e}")
            else:
                await self.post_log(log_embed(fix, self.target, undone=True))
                self.notice = Notice.success(f"Undone: {fix.title}.")
        await self._draw(interaction)
