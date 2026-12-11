"""A release as an embed, and /patchnotes' pages."""

from datetime import UTC, datetime, time

import discord

from butterbot.core import embeds
from butterbot.core.changelog import Release
from butterbot.core.pagination import PaginatedView
from butterbot.features.patchnotes import rules


def release_embed(
    release: Release, page: int | None = None, total: int | None = None
) -> discord.Embed:
    # Noon UTC shows the same day in every reader's time zone.
    released = datetime.combine(release.released, time(12), tzinfo=UTC)
    embed = embeds.make(
        f"🛠️ Butterbot v{release.version}",
        description=f"Released {embeds.date(released)}\n\n"
        + rules.release_text(release),
        color=embeds.Color.SUCCESS,
    )
    if page and total:
        embed.set_footer(text=f"Version {page} of {total} • newest first")
    return embed


class HistoryView(PaginatedView):
    """Pages through every release, newest first, one per page."""

    def __init__(
        self, releases: list[Release], interaction: discord.Interaction, start: int = 0
    ) -> None:
        super().__init__(
            releases,
            interaction,
            entries_per_page=1,
            timeout=120,
            owner_hint="Run `/patchnotes` yourself.",
        )
        self.page = start
        self._sync_buttons()

    def generate_embed(self) -> discord.Embed:
        return release_embed(
            self.data[self.page], page=self.page + 1, total=len(self.data)
        )
