"""/player screens: the tabs, the Fix forms, confirming and undoing.

The panel is one private message. Its buttons change with what it shows: the
tabs, a picker (items, bets), or a fix waiting to be confirmed.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime

import discord

from butterbot.core import embeds
from butterbot.core.clock import utcnow
from butterbot.core.embeds import Color, Icon, money, signed
from butterbot.core.notice import Notice
from butterbot.core.views import OwnedView
from butterbot.features.economy import ledger, titles
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.ledger import BANK, WALLET
from butterbot.features.economy.repository import LedgerEntry
from butterbot.features.player import rules
from butterbot.features.player.repository import PlayerState
from butterbot.features.player.service import (
    Fix,
    PlayerService,
    Undo,
    fixable_items,
    item_name,
)
from butterbot.features.steal import config as steal_config
from butterbot.features.work import rules as work_rules

TABS = {
    "overview": ("Overview", "👤"),
    "money": ("Money", "💸"),
    "work": ("Work", "⛏️"),
    "games": ("Games", "🎲"),
    "fix": ("Fix", "🛠️"),
}


# ---------------- Embeds ----------------


def _level_line(state: PlayerState, kind: str, slot: str) -> str:
    work = state.work[kind]
    start = work_rules.xp_for_level(work.level)
    span = max(work_rules.next_level_xp(work.level) - start, 1)
    done = (work.xp - start) / span
    tool = state.equipped.get(slot)
    held = work_rules.tool_display_name(tool) if tool else "no tool"
    return f"Level {work.level} ({max(done, 0):.0%} to {work.level + 1}) • {held}"


def _steal_line(state: PlayerState, now: datetime) -> str:
    parts = []
    if state.last_stole and state.last_stole + steal_config.STEAL_COOLDOWN > now:
        parts.append(
            f"can steal {embeds.relative(state.last_stole + steal_config.STEAL_COOLDOWN)}"
        )
    if state.last_stolen and (
        state.last_stolen + steal_config.STOLEN_FROM_COOLDOWN > now
    ):
        until = state.last_stolen + steal_config.STOLEN_FROM_COOLDOWN
        parts.append(f"protected until {embeds.relative(until)}")
    return " • ".join(parts) or "No cooldowns"


def overview_embed(
    user: discord.abc.User, state: PlayerState, now: datetime | None = None
) -> discord.Embed:
    now = now or utcnow()
    embed = embeds.info(f"👤 Player: {user.display_name}", user=user)
    embed.description = f"{user.mention} • `{user.id}`"
    embed.add_field(name=f"{Icon.WALLET} Wallet", value=money(state.wallet))
    embed.add_field(
        name=f"{Icon.BANK} Bank",
        value=f"{money(state.bank.balance)} / {money(state.bank.cap)} "
        f"(level {state.bank.level})",
    )
    daily = f"{state.streak}-day streak (best {state.best_streak})"
    if state.last_daily:
        daily += f" • claimed {embeds.relative(state.last_daily)}"
    embed.add_field(name=f"{Icon.STREAK} Daily", value=daily, inline=False)
    embed.add_field(
        name="⛏️ Mining", value=_level_line(state, "mining", "pickaxe"), inline=False
    )
    embed.add_field(
        name="🎣 Fishing",
        value=_level_line(state, "fishing", "fishingrod"),
        inline=False,
    )
    if state.titles:
        shown = titles.title(state.shown_title)
        embed.add_field(
            name="🏷️ Titles",
            value=f"{shown.label if shown else 'None shown'} "
            f"(owns {len(state.titles)})",
        )
    embed.add_field(
        name="🎟️ Lottery",
        value=f"{state.tickets_today} ticket(s) tonight, {state.free_today} free • "
        f"{state.saved_tickets} saved",
    )
    embed.add_field(name="🕵️ Steal", value=_steal_line(state, now), inline=False)
    for bet in state.open_bets:
        since = f", placed {embeds.relative(bet.placed_at)}" if bet.placed_at else ""
        embed.add_field(
            name="⚠️ Open bet",
            value=f"{money(bet.amount)} on {bet.game}{since}",
            inline=False,
        )
    return embed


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
        detail.append(f"{entry.note} ticket(s)")
    if entry.other_id:
        detail.append(f"<@{entry.other_id}>")
    where = " 🏦" if entry.account == BANK else ""
    when = embeds.relative(datetime.fromisoformat(entry.at + "+00:00"))
    extra = f" ({', '.join(detail)})" if detail else ""
    return (
        f"{when} {label}{extra}{where} **{signed(entry.change)}** → "
        f"{money(entry.balance)}"
    )


def money_embed(user: discord.abc.User, entries: list[LedgerEntry]) -> discord.Embed:
    embed = embeds.info(
        f"💸 Money: {user.display_name}",
        user=user,
        footer="Newest first • 🏦 is the bank, the rest the wallet • Kept 90 days",
    )
    lines, size = [], 0
    for entry in entries:
        line = entry_line(entry)
        if size + len(line) > 3900:
            break
        lines.append(line)
        size += len(line) + 1
    embed.description = "\n".join(lines) or "No money has moved since the ledger began."
    return embed


def fix_embed(fix: Fix, user: discord.abc.User, notify: bool) -> discord.Embed:
    embed = embeds.make(
        f"🛠️ {fix.title}?",
        description=f"For {user.mention}",
        color=Color.WARNING,
        user=user,
    )
    embed.add_field(name="Before", value=fix.before)
    embed.add_field(name="After", value=fix.after)
    embed.add_field(name="Reason", value=embeds.clip(fix.reason), inline=False)
    embed.set_footer(
        text="The player will get a DM about it"
        if notify
        else "The player won't be told"
    )
    return embed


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


class FixModal(discord.ui.Modal):
    """An item or bet to pick, or a value (unless the fix needs neither), a
    reason, and whether to DM the player."""

    def __init__(
        self,
        panel: "PlayerPanel",
        title: str,
        build: Callable[[str, str], Awaitable[Fix]],
        value_label: str | None = None,
        placeholder: str = "",
        choices: tuple[str, str, list[discord.SelectOption]] | None = None,
    ) -> None:
        super().__init__(title=title)
        self.panel, self.build = panel, build
        self.value = self.choice = None
        if choices:  # (label, description, options)
            label, about, options = choices
            self.choice = discord.ui.Select(options=options)
            self.add_item(
                discord.ui.Label(text=label, description=about, component=self.choice)
            )
        if value_label:
            self.value = discord.ui.TextInput(placeholder=placeholder, max_length=30)
            self.add_item(discord.ui.Label(text=value_label, component=self.value))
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
        if self.choice is not None:
            value = self.choice.values[0]
        else:
            value = self.value.value if self.value is not None else ""
        await self.panel.preview(
            interaction,
            lambda: self.build(value, self.reason.value),
            notify=self.notify.value,
        )


def item_options(state) -> list[discord.SelectOption]:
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


def bet_options(state) -> list[discord.SelectOption]:
    return [
        discord.SelectOption(
            label=f"{money(bet.amount)} on {bet.game}"[:100], value=str(bet.id)
        )
        for bet in state.open_bets[:25]
    ]


class PlayerPanel(OwnedView):
    remove_on_timeout = True

    def __init__(
        self,
        service: PlayerService,
        target: discord.User,
        owner_id: int,
        pages: dict[str, Callable[[], Awaitable[list[discord.Embed]]]],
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
        self.mode = "tabs"  # or "confirm"
        self.notice: Notice | None = None
        self.pending: Fix | None = None
        self.notify = False
        self.undo: tuple[Fix, Undo, datetime] | None = None

    # ---- drawing ----

    async def embeds(self) -> list[discord.Embed]:
        if self.mode == "confirm" and self.pending:
            return [fix_embed(self.pending, self.target, self.notify)]
        if self.tab == "overview":
            shown = [
                overview_embed(self.target, await self.service.state(self.target.id))
            ]
        elif self.tab == "money":
            shown = [
                money_embed(self.target, await self.service.history(self.target.id))
            ]
        elif self.tab == "fix":
            shown = [self._fix_help()]
        else:
            shown = await self.pages[self.tab]()
        if self.notice:
            shown[0].description = f"{self.notice.text}\n\n{shown[0].description or ''}"
            shown[0].color = self.notice.color
        return shown

    def _fix_help(self) -> discord.Embed:
        return embeds.info(
            f"🛠️ Fix: {self.target.display_name}",
            description=(
                "Pick what to change. Each fix asks for a reason, shows the change "
                "before it's made, is posted to the error log channel, and (most) "
                "can be undone for 10 minutes.\n"
                "-# Money: `+5k` adds, `-5k` takes, `1m` sets."
            ),
            user=self.target,
        )

    def _button(
        self, label: str, emoji: str | None, style, callback, row: int, disabled=False
    ):
        button = discord.ui.Button(
            label=label, emoji=emoji, style=style, row=row, disabled=disabled
        )
        button.callback = callback
        self.add_item(button)

    async def _draw(self, interaction: discord.Interaction) -> None:
        await self.layout()
        await interaction.response.edit_message(embeds=await self.embeds(), view=self)

    async def layout(self) -> None:
        """Put on the buttons for what the panel shows now."""
        self.clear_items()
        primary, grey = discord.ButtonStyle.primary, discord.ButtonStyle.secondary
        if self.mode == "confirm":
            self._button("Confirm", "✅", discord.ButtonStyle.success, self._confirm, 0)
            self._button("Cancel", None, grey, self._cancel, 0)
        else:
            for key, (label, emoji) in TABS.items():
                self._button(label, emoji, primary, self._tab(key), 0, key == self.tab)
            if self.tab == "fix":
                self._fix_buttons()
            if self.undo and utcnow() - self.undo[2] < rules.UNDO_FOR:
                self._button("Undo", "↩️", discord.ButtonStyle.danger, self._undo, 3)

    def _fix_buttons(self) -> None:
        grey = discord.ButtonStyle.secondary
        forms = [
            ("Wallet", "💰", "Adjust wallet", "Amount", "+5k, -5k or 1m",
             lambda v, r: self.service.money(self.target.id, WALLET, v, self.owner_id, r)),
            ("Bank", "🏦", "Adjust bank", "Amount", "+5k, -5k or 1m",
             lambda v, r: self.service.money(self.target.id, BANK, v, self.owner_id, r)),
            ("Bank level", "📈", "Set bank level", "Level", "1 to 30",
             lambda v, r: self.service.bank_level(self.target.id, v, self.owner_id, r)),
            ("Streak", "🔥", "Set daily streak", "Days", "e.g. 12",
             lambda v, r: self.service.streak(self.target.id, v, self.owner_id, r)),
            ("Mining level", "⛏️", "Set mining level", "Level", "e.g. 34",
             lambda v, r: self.service.work_level(self.target.id, "mining", v, self.owner_id, r)),
            ("Fishing level", "🎣", "Set fishing level", "Level", "e.g. 12",
             lambda v, r: self.service.work_level(self.target.id, "fishing", v, self.owner_id, r)),
            ("Cooldowns", "⏱️", "Clear steal cooldowns", None, "",
             lambda v, r: self.service.clear_cooldowns(self.target.id, self.owner_id, r)),
        ]  # fmt: skip
        for i, (label, emoji, title, value_label, hint, build) in enumerate(forms):
            self._button(
                label,
                emoji,
                grey,
                self._form(title, build, value_label, hint),
                1 + i // 4,
            )
        self._button("Items", "🧰", grey, self._items, 2)
        self._button("Refund bet", "↩️", grey, self._bets, 2)

    def _tab(self, key: str):
        async def show(interaction: discord.Interaction) -> None:
            self.tab, self.notice = key, None
            await self._draw(interaction)

        return show

    def _form(self, title, build, value_label, hint):
        async def open_form(interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(
                FixModal(self, title, build, value_label, hint)
            )

        return open_form

    async def _items(self, interaction: discord.Interaction) -> None:
        state = await self.service.state(self.target.id)

        def build(choice: str, reason: str) -> Awaitable[Fix]:
            return self.service.toggle_item(
                self.target.id, choice, self.owner_id, reason
            )

        choices = (
            "Item",
            "Give one they don't own, or take one away",
            item_options(state),
        )
        await interaction.response.send_modal(
            FixModal(self, "Give or take an item", build, choices=choices)
        )

    async def _bets(self, interaction: discord.Interaction) -> None:
        state = await self.service.state(self.target.id)
        if not state.open_bets:
            self.notice = Notice.failure("They have no open bets.")
            await self._draw(interaction)
            return

        def build(choice: str, reason: str) -> Awaitable[Fix]:
            return self.service.refund_bet(
                self.target.id, int(choice), self.owner_id, reason
            )

        choices = ("Bet", "Its money goes back to their wallet", bet_options(state))
        await interaction.response.send_modal(
            FixModal(self, "Refund a stuck bet", build, choices=choices)
        )

    async def preview(
        self,
        interaction: discord.Interaction,
        build: Callable[[], Awaitable[Fix]],
        notify: bool = False,
    ) -> None:
        try:
            self.pending = await build()
        except rules.BadInput as e:
            self.mode, self.notice = "tabs", Notice.failure(str(e))
            await self._draw(interaction)
            return
        self.mode, self.notify, self.notice = "confirm", notify, None
        await self._draw(interaction)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        self.mode, self.pending, self.notice = "tabs", None, None
        await self._draw(interaction)

    async def _confirm(self, interaction: discord.Interaction) -> None:
        fix, self.pending, self.mode = self.pending, None, "tabs"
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
