"""A private checklist panel for removing saved entries (leaderboard players):
tick them in menus, then press Remove. Used by the mod tools
`/valorant-remove` and `/tft-remove`."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import discord

from butterbot.core import layout
from butterbot.core.embeds import Color, clip, plural

PER_MENU = 25  # Discord's most options in one menu
MENUS = 4  # menus on the panel: up to 100 entries
TIMEOUT = 300


@dataclass(frozen=True)
class Entry:
    key: str  # what the remove callback gets back
    label: str  # e.g. "name#tag"
    detail: str = ""  # a grey line under it, e.g. the rank


class RemoveChecklist(layout.OwnedLayout):
    """Entries in menus of 25 (A to Z), more than one tickable at a time;
    Remove deletes the ticked ones through `remove(keys)`, which returns the
    keys it removed. The panel stays open to remove more."""

    def __init__(
        self,
        owner_id: int,
        title: str,
        entries: list[Entry],
        remove: Callable[[list[str]], Awaitable[list[str]]],
        *,
        hint: str = "",
    ) -> None:
        super().__init__(owner_id, hint=hint, timeout=TIMEOUT)
        self.title, self.remove = title, remove
        self.entries = sorted(entries, key=lambda e: e.label.lower())
        self.ticked: set[str] = set()
        self.notice = ""
        self.busy = False  # a second Remove click while one runs does nothing

    def _menus(self) -> list[list[Entry]]:
        shown = self.entries[: PER_MENU * MENUS]
        return [shown[i : i + PER_MENU] for i in range(0, len(shown), PER_MENU)]

    def draw(self) -> None:
        items: list[discord.ui.Item] = [layout.heading(f"🗑️ {self.title}")]
        if self.notice:
            items.append(layout.text(self.notice))
        menus = self._menus()
        if not menus:
            items.append(layout.text("Nobody left to remove."))
        else:
            items.append(layout.text("Tick who to remove, then press **Remove**."))
        for chunk in menus:
            first, last = chunk[0].label[:1].upper(), chunk[-1].label[:1].upper()
            menu = discord.ui.Select(
                placeholder=f"Players {first}–{last}" if len(menus) > 1 else "Players",
                min_values=0,
                max_values=len(chunk),
                options=[
                    discord.SelectOption(
                        label=clip(e.label, 100),
                        value=e.key,
                        description=clip(e.detail, 100) or None,
                        default=e.key in self.ticked,
                    )
                    for e in chunk
                ],
            )
            menu.callback = self._picker(menu, {e.key for e in chunk})
            items.append(layout.row(menu))
        if len(self.entries) > PER_MENU * MENUS:
            items.append(layout.small(f"Showing the first {PER_MENU * MENUS} (A to Z)"))
        count = len(self.ticked)
        items.append(
            layout.row(
                layout.button(
                    f"Remove {plural(count, 'player')}" if count else "Remove",
                    self._remove if count and not self.busy else None,
                    emoji="🗑️",
                    style=discord.ButtonStyle.danger,
                )
            )
        )
        self.add_item(layout.card(*items, color=Color.WARNING))

    def _picker(self, menu: discord.ui.Select, keys: set[str]):
        async def picked(interaction: discord.Interaction) -> None:
            self.ticked = (self.ticked - keys) | set(menu.values)
            await self.show(interaction)

        return picked

    async def _remove(self, interaction: discord.Interaction) -> None:
        if self.busy or not self.ticked:
            return
        self.busy = True
        ticked = [e for e in self.entries if e.key in self.ticked]
        try:
            removed = set(await self.remove([e.key for e in ticked]))
        finally:
            self.busy = False
        gone = [e.label for e in ticked if e.key in removed]
        self.entries = [e for e in self.entries if e.key not in removed]
        self.ticked = set()
        self.notice = (
            f"✅ Removed **{plural(len(gone), 'player')}**: {', '.join(gone)}"
            if gone
            else "Nobody was removed: they were gone already."
        )
        await self.show(interaction)
