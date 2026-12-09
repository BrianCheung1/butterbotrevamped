"""Finds merged PRs that are running but not yet announced, and drafts a note."""

from dataclasses import dataclass

from butterbot.features.patchnotes import rules
from butterbot.features.patchnotes.github import Git, GitHub
from butterbot.features.patchnotes.repository import Draft, PatchNoteRepository


@dataclass(frozen=True)
class CheckResult:
    draft: Draft | None
    baseline: int = 0  # PRs recorded as already handled on the first run
    message: str = ""


class PatchNoteService:
    def __init__(
        self,
        repo: PatchNoteRepository,
        github: GitHub | None = None,
        git: Git | None = None,
    ) -> None:
        self.repo = repo
        self.github = github or GitHub()
        self.git = git or Git()
        self.repo_url: str | None = None

    async def check(self) -> CheckResult:
        repo_name = await self.git.repo()
        if repo_name is None:
            return CheckResult(None, message="Couldn't tell which GitHub repo this is.")
        self.repo_url = f"https://github.com/{repo_name}"
        pulls = await self.github.merged_pulls(repo_name)
        handled = await self.repo.handled()

        if not handled:
            # First run: PRs written before automation have no '## Patch notes'
            # section; count them as announced instead of drafting them all.
            old = [p.number for p in pulls if not rules.has_section(p.body)]
            await self.repo.record_baseline(old)
            handled = set(old)
            if len(old) == len(pulls):
                return CheckResult(
                    None, baseline=len(old), message="Baseline recorded."
                )

        new = [
            p
            for p in pulls
            if p.number not in handled and await self.git.contains(p.merge_sha)
        ]
        if not new:
            return CheckResult(None, message="No new merged PRs to announce.")
        lines = rules.draft_lines(new)
        draft = await self.repo.create_draft(lines, sorted(p.number for p in new))
        return CheckResult(draft, message=f"Drafted from {len(new)} PR(s).")
