"""Automated patch notes, with fake GitHub and git."""

import pytest

from butterbot.features.patchnotes import rules
from butterbot.features.patchnotes.github import PullRequest, repo_from_remote
from butterbot.features.patchnotes.repository import DraftClosed, PatchNoteRepository
from butterbot.features.patchnotes.service import PatchNoteService


def pr(number, title="Title", body="", merged="2026-12-0%dT00:00:00Z", sha=None):
    return PullRequest(
        number=number,
        title=title,
        body=body,
        url=f"https://github.com/o/r/pull/{number}",
        merge_sha=sha or f"sha{number}",
        merged_at=merged % min(number, 9) if "%d" in merged else merged,
    )


NOTES = "Intro\n\n## Patch notes\n- fixed the OSRS prices\n* Added /movie-watch\n\n## Tests\n- 12 pass"


class FakeGitHub:
    def __init__(self, pulls):
        self.pulls = pulls

    async def merged_pulls(self, repo):
        return self.pulls


class FakeGit:
    def __init__(self, deployed):
        self.deployed = set(deployed)

    async def repo(self):
        return "o/r"

    async def contains(self, sha):
        return sha in self.deployed


# ---------------- Rules ----------------


def test_section_bullets_are_used_and_case_is_kept():
    assert rules.patch_lines(pr(1, body=NOTES)) == [
        "fixed the OSRS prices",
        "Added /movie-watch",
    ]
    assert rules.draft_lines([pr(1, body=NOTES)])[0] == "Fixed the OSRS prices"


def test_section_stops_before_a_footer():
    body = (
        "## Patch notes\n- Removed old commands\n\n"
        "🤖 Generated with [Claude Code](https://claude.com/claude-code)"
    )
    assert rules.patch_lines(pr(1, body=body)) == ["Removed old commands"]


def test_title_is_used_without_a_section():
    assert rules.patch_lines(pr(1, title="Fix heist", body="no section")) == [
        "Fix heist"
    ]


def test_draft_lines_are_oldest_first_without_repeats():
    a = pr(2, body="## Patch notes\n- B\n- shared")
    b = pr(1, body="## Patch notes\n- A\n- Shared")
    assert rules.draft_lines([a, b]) == ["A", "Shared", "B"]


def test_semicolons_cant_split_a_line():
    assert rules.tidy("a; b") == "A, b"


def test_edit_text_parsing():
    assert rules.parse_text("- one\n\n2. two\nthree  ") == ["One", "Two", "Three"]


def test_stored_notes_keep_capitals():
    assert rules.stored("fixed OSRS;added X") == ["Fixed OSRS", "Added X"]


def test_repo_from_remote():
    assert repo_from_remote("https://github.com/a/b.git") == "a/b"
    assert repo_from_remote("git@github.com:a/b.git") == "a/b"
    assert repo_from_remote("https://gitlab.com/a/b") is None


# ---------------- Service ----------------


def make(db, pulls, deployed):
    return PatchNoteService(
        PatchNoteRepository(db), FakeGitHub(pulls), FakeGit(deployed)
    )


async def test_first_run_records_old_prs_as_a_baseline(db):
    pulls = [pr(1), pr(2)]
    result = await make(db, pulls, ["sha1", "sha2"]).check()
    assert result.draft is None and result.baseline == 2
    assert await PatchNoteRepository(db).handled() == {1, 2}


async def test_first_run_still_drafts_prs_written_for_automation(db):
    pulls = [pr(1), pr(2, body=NOTES)]
    result = await make(db, pulls, ["sha1", "sha2"]).check()
    assert result.draft.pr_numbers == [2]
    assert result.draft.lines[0] == "Fixed the OSRS prices"


async def test_only_deployed_unhandled_prs_are_drafted(db):
    repo = PatchNoteRepository(db)
    await repo.record_baseline([1])
    pulls = [pr(1), pr(2), pr(3)]
    result = await make(db, pulls, ["sha1", "sha2"]).check()  # 3 isn't deployed yet
    assert result.draft.pr_numbers == [2]
    again = await make(db, pulls, ["sha1", "sha2"]).check()
    assert again.draft is None
    later = await make(db, pulls, ["sha1", "sha2", "sha3"]).check()
    assert later.draft.pr_numbers == [3]


async def test_post_saves_numbered_notes(db):
    repo = PatchNoteRepository(db)
    await repo.record_baseline([1])
    first = (
        await make(db, [pr(1), pr(2, title="Two")], ["sha1", "sha2"]).check()
    ).draft
    note = await repo.post_draft(first.id, 9, "owner")
    assert (note.number, note.changes, note.author_name) == (1, "Two", "owner")
    second = (
        await make(db, [pr(2), pr(3, title="Three")], ["sha2", "sha3"]).check()
    ).draft
    assert (await repo.post_draft(second.id, 9, "owner")).number == 2
    with pytest.raises(DraftClosed):
        await repo.post_draft(second.id, 9, "owner")


async def test_edit_then_post_uses_the_edited_text(db):
    repo = PatchNoteRepository(db)
    await repo.record_baseline([1])
    draft = (await make(db, [pr(2)], ["sha2"]).check()).draft
    await repo.update_draft(draft.id, ["Better wording", "Second line"])
    note = await repo.post_draft(draft.id, 9, "owner")
    assert note.changes == "Better wording;Second line"


async def test_skip_marks_prs_handled_and_posts_nothing(db):
    repo = PatchNoteRepository(db)
    await repo.record_baseline([1])
    draft = (await make(db, [pr(2)], ["sha2"]).check()).draft
    await repo.skip_draft(draft.id)
    assert await repo.notes() == []
    assert (await make(db, [pr(2)], ["sha2"]).check()).draft is None
    with pytest.raises(DraftClosed):
        await repo.update_draft(draft.id, ["x"])


async def test_notes_are_numbered_by_id_even_with_equal_timestamps(db):
    await db.connection.executemany(
        "INSERT INTO patch_notes (author_id, author_name, changes, timestamp) "
        "VALUES (1, 'a', ?, '2026-01-01 00:00:00')",
        [("first",), ("second",), ("third",)],
    )
    await db.connection.commit()
    notes = await PatchNoteRepository(db).notes()
    assert [(n.number, n.changes) for n in notes] == [
        (1, "first"),
        (2, "second"),
        (3, "third"),
    ]


def test_links_and_pr_numbers_are_removed():
    assert rules.tidy("Fixed [OSRS prices](https://x.y/z) (#12)") == "Fixed OSRS prices"
    assert rules.tidy("see https://example.com for more") == "See for more"


def test_a_generated_line_is_never_a_change():
    body = "## Patch notes\nGenerated with [Claude Code](https://claude.com)"
    assert rules.patch_lines(pr(1, title="Fix heist", body=body)) == ["Fix heist"]


# ---------------- GitHub outages ----------------


def _github_failing(*errors):
    """A GitHub client whose requests raise `errors` in turn, then succeed."""
    import aiohttp

    from butterbot.features.patchnotes.github import GitHub

    calls = []

    class Flaky(GitHub):
        async def _get(self, url, params, headers):
            calls.append(url)
            if len(calls) <= len(errors):
                error = errors[len(calls) - 1]
                if isinstance(error, int):
                    info = aiohttp.RequestInfo(url, "GET", {}, url)
                    raise aiohttp.ClientResponseError(info, (), status=error)
                raise error
            return [{"number": 1, "title": "t", "body": "", "html_url": "u",
                     "merge_commit_sha": "s", "merged_at": "2026-01-01"}]  # fmt: skip

    return Flaky(token="x"), calls


async def test_github_503_is_retried(monkeypatch):
    from butterbot.features.patchnotes import github

    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(github.asyncio, "sleep", sleep)
    client, calls = _github_failing(503, TimeoutError())
    pulls = await client.merged_pulls("o/r")
    assert [p.number for p in pulls] == [1]
    assert len(calls) == 3 and slept == list(github.RETRY_DELAYS)


async def test_github_still_down_gives_one_clear_error(monkeypatch):
    import pytest

    from butterbot.features.patchnotes import github

    async def sleep(seconds):
        pass

    monkeypatch.setattr(github.asyncio, "sleep", sleep)
    client, calls = _github_failing(503, 503, 503)
    with pytest.raises(github.GitHubUnavailable, match="503"):
        await client.merged_pulls("o/r")
    assert len(calls) == 3


async def test_github_401_is_not_retried():
    import aiohttp
    import pytest

    client, calls = _github_failing(401)
    with pytest.raises(aiohttp.ClientResponseError):
        await client.merged_pulls("o/r")
    assert len(calls) == 1


async def test_history_pages_newest_first_with_the_shared_pager():
    from datetime import UTC, datetime

    from butterbot.features.patchnotes.repository import Note
    from butterbot.features.patchnotes.views import HistoryView
    from tests.fakes import FakeInteraction, FakeUser

    at = datetime(2026, 1, 1, tzinfo=UTC)
    notes = [Note(n, n, "Dev", f"- change {n}", None, at) for n in (1, 2, 3)]
    view = HistoryView(notes, FakeInteraction(FakeUser(7)))
    assert view.embed().title == "🛠️ Patch #3"
    press = FakeInteraction(FakeUser(7))
    await view.last_button.callback(press)
    assert press.edits[-1]["embed"].title == "🛠️ Patch #1"
    assert not await view.interaction_check(FakeInteraction(FakeUser(8)))
