"""A release as an embed, and /patchnotes: a list of versions to pick from."""

from datetime import UTC, datetime, time

import discord

from butterbot.core import embeds
from butterbot.core.changelog import Release
from butterbot.core.pagination import page_buttons
from butterbot.core.views import UNTIL_RESTART, OwnedView
from butterbot.features.patchnotes import rules

PER_PAGE = 10  # versions on one page of the list


def released_at(release: Release) -> str:
    """The release day as a Discord date. Noon UTC is the same day in every
    reader's time zone."""
    return embeds.date(datetime.combine(release.released, time(12), tzinfo=UTC))


def release_embed(release: Release) -> discord.Embed:
    return embeds.make(
        f"🛠️ Butterbot v{release.version}",
        description=f"Released {released_at(release)}\n\n"
        + rules.release_text(release),
        color=embeds.Color.SUCCESS,
    )


class PatchNotesView(OwnedView):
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
        self.pages = (len(releases) - 1) // PER_PAGE + 1
        self.open: int | None = None  # index of the release being read
        self.page = 0
        if open_version is not None:
            self._open(
                next(i for i, r in enumerate(releases) if r.version == open_version)
            )
        self._build()

    # ---------------- Screens ----------------

    def embed(self) -> discord.Embed:
        if self.open is not None:
            embed = release_embed(self.releases[self.open])
            embed.set_footer(
                text=f"Version {self.open + 1} of {len(self.releases)} • newest first"
            )
            return embed
        shown = self._page_releases()
        now = f"Butterbot is on **v{self.current}**.\n\n" if self.current else ""
        embed = embeds.info(
            "🛠️ Patch notes",
            description=now
            + "\n\n".join(
                f"**v{r.version}** • {released_at(r)}\n{r.summary}" for r in shown
            )
            + "\n\nPick a version below to read the whole patch.",
        )
        if self.pages > 1:
            embed.set_footer(text=f"Page {self.page + 1} of {self.pages}")
        return embed

    def _page_releases(self) -> list[Release]:
        return self.releases[self.page * PER_PAGE : (self.page + 1) * PER_PAGE]

    def _build(self) -> None:
        self.clear_items()
        if self.open is None:
            menu = discord.ui.Select(
                placeholder="Read a version…",
                options=[
                    discord.SelectOption(
                        label=f"v{r.version}",
                        value=r.version,
                        description=embeds.clip(r.summary, 100),
                    )
                    for r in self._page_releases()
                ],
            )
            menu.callback = self._pick
            self.add_item(menu)
            if self.pages > 1:
                for button in page_buttons(self.page, self.pages, self._turn, row=1):
                    self.add_item(button)
            return
        back = discord.ui.Button(
            label="All versions", emoji="📜", style=discord.ButtonStyle.blurple
        )
        back.callback = self._back
        self.add_item(back)
        for label, emoji, step in (("Newer", "◀️", -1), ("Older", "▶️", 1)):
            target = self.open + step
            button = discord.ui.Button(
                label=label,
                emoji=emoji,
                style=discord.ButtonStyle.gray,
                disabled=not 0 <= target < len(self.releases),
            )
            button.callback = lambda i, target=target: self._show(i, target)
            self.add_item(button)

    # ---------------- Moving around ----------------

    def _open(self, index: int) -> None:
        self.open = index
        self.page = index // PER_PAGE  # Back returns to the page holding it

    async def _redraw(self, interaction: discord.Interaction) -> None:
        self._build()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    async def _pick(self, interaction: discord.Interaction) -> None:
        version = interaction.data["values"][0]
        index = next(i for i, r in enumerate(self.releases) if r.version == version)
        await self._show(interaction, index)

    async def _show(self, interaction: discord.Interaction, index: int) -> None:
        self._open(index)
        await self._redraw(interaction)

    async def _turn(self, interaction: discord.Interaction, page: int) -> None:
        self.page = page
        await self._redraw(interaction)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.open = None
        await self._redraw(interaction)
