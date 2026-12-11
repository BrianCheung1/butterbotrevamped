"""Reads CHANGELOG.md and decides which releases to announce."""

import asyncio
from collections.abc import Callable

from butterbot.core import changelog, git
from butterbot.core.changelog import ChangelogError, Release
from butterbot.core.logger import setup_logger
from butterbot.features.patchnotes import rules
from butterbot.features.patchnotes.repository import PatchNoteRepository

logger = setup_logger("PatchNotes")


class PatchNoteService:
    def __init__(
        self,
        repo: PatchNoteRepository,
        load: Callable[[], list[Release]] = changelog.load,
        branch_under_test: Callable[[], str | None] = git.branch_under_test,
    ) -> None:
        self.repo = repo
        self._load = load
        self._branch_under_test = branch_under_test

    async def releases(self) -> list[Release]:
        """Every release, newest first; [] if the changelog is broken (the
        tests catch that before a merge, so this is only a safety net)."""
        try:
            return await asyncio.to_thread(self._load)
        except ChangelogError as e:
            logger.error(f"CHANGELOG.md can't be read: {e}")
            return []

    async def claim_new(self) -> list[Release]:
        """The releases to announce now, oldest first. Nothing on a branch
        under test: its release is announced once, when it's merged into main.

        Every version in the file is recorded before posting, so a crash
        mid-post can't announce a release twice.
        """
        if await asyncio.to_thread(self._branch_under_test):
            return []
        releases = await self.releases()
        new = rules.to_announce(releases, await self.repo.announced())
        await self.repo.record([r.version for r in releases])
        return new
