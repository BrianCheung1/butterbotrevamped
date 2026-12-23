"""A release as a card, and /patchnotes: a list of versions to pick from."""

from datetime import UTC, datetime, time

import discord

from butterbot.core import embeds, layout
from butterbot.core.changelog import Release
from butterbot.core.embeds import Color
from butterbot.core.pagination import page_buttons, page_count
from butterbot.core.views import UNTIL_RESTART
from butterbot.features.patchnotes import rules

PER_PAGE = 10  # versions on one page of the list


def released_at(release: Release) -> str:
    """The release day as a Discord date. Noon UTC is the same day in every
    reader's time zone."""
    return embeds.date(datetime.combine(release.released, time(12), tzinfo=UTC))


def release_items(release: Release) -> list[discord.ui.Item]:
    """A release's card items: the version, its day, then what changed."""
    return [
        layout.heading(f"🛠️ Butterbot v{release.version}"),
        layout.text(f"Released {released_at(release)}"),
        layout.divider(),
        layout.text(rules.release_text(release)),
    ]


def release_card(release: Release) -> layout.Still:
    """The post announcing a release in every patch notes channel."""
    return layout.Still(layout.card(*release_items(release), color=Color.SUCCESS))


class PatchNotesView(layout.OwnedLayout):
    """The list of versions, newest first, with a menu to open one; an open
    version has Newer / Older buttons and a way back to the list."""

    def __init__(
        self,
        releases: list[Release],
        interaction: discord.Interaction,
        open_version: str | None = None,
        current: str | None = None,
    ) -> None:
        super().__init__(
            interaction.user.id,
            hint="Run `/patchnotes` yourself.",
            timeout=UNTIL_RESTART,
            origin=interaction,
        )
        self.releases = releases
        self.current = current  # the version the bot runs
        self.pages = page_count(len(releases), PER_PAGE)
        self.reading: int | None = None  # index of the release being read
        self.page = 0
        if open_version is not None:
            self._open(
                next(i for i, r in enumerate(releases) if r.version == open_version)
            )

    # ---------------- Screens ----------------

    def draw(self) -> None:
        if self.reading is not None:
            self._draw_release()
            return
        shown = self._page_releases()
        menu = discord.ui.Select(
            placeholder="Read a version…",
            options=[
                discord.SelectOption(
                    label=f"v{r.version}",
                    value=r.version,
                    description=embeds.clip(r.summary, 100),
                )
                for r in shown
            ],
        )
        menu.callback = self._pick
        items = [layout.heading("🛠️ Patch notes")]
        if self.current:
            items.append(layout.text(f"Butterbot is on **v{self.current}**."))
        items.append(
            layout.text(
                "\n\n".join(
                    f"**v{r.version}** • {released_at(r)}\n{r.summary}" for r in shown
                )
            )
        )
        # The menu picks what the card shows: inside it.
        items.append(layout.row(menu))
        if self.pages > 1:
            items.append(layout.small(f"Page {self.page + 1}/{self.pages}"))
        self.add_item(layout.card(*items))
        if self.pages > 1:
            self.add_item(layout.row(*page_buttons(self.page, self.pages, self._turn)))

    def _draw_release(self) -> None:
        release = self.releases[self.reading]
        self.add_item(
            layout.card(
                *release_items(release),
                layout.small(
                    f"Version {self.reading + 1} of {len(self.releases)} • newest first"
                ),
                color=Color.SUCCESS,
            )
        )
        buttons = [layout.button("All versions", self._back, emoji="📜")]
        for label, emoji, step in (("Newer", "◀️", -1), ("Older", "▶️", 1)):
            target = self.reading + step
            go = None
            if 0 <= target < len(self.releases):

                async def go(interaction, target=target) -> None:
                    await self._read(interaction, target)

            buttons.append(layout.button(label, go, emoji=emoji))
        self.add_item(layout.row(*buttons))

    def _page_releases(self) -> list[Release]:
        return self.releases[self.page * PER_PAGE : (self.page + 1) * PER_PAGE]

    # ---------------- Moving around ----------------

    def _open(self, index: int) -> None:
        self.reading = index
        self.page = index // PER_PAGE  # Back returns to the page holding it

    async def _pick(self, interaction: discord.Interaction) -> None:
        version = interaction.data["values"][0]
        index = next(i for i, r in enumerate(self.releases) if r.version == version)
        await self._read(interaction, index)

    async def _read(self, interaction: discord.Interaction, index: int) -> None:
        self._open(index)
        await self.show(interaction)

    async def _turn(self, interaction: discord.Interaction, page: int) -> None:
        self.page = page
        await self.show(interaction)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.reading = None
        await self.show(interaction)
