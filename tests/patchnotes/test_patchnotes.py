"""Patch notes from CHANGELOG.md: the file's format, which releases are
announced (once, and only from main), and /patchnotes."""

from datetime import date

import pytest

from butterbot.core import changelog
from butterbot.core.changelog import ChangelogError, Release
from butterbot.features.patchnotes import rules
from butterbot.features.patchnotes.cog import PatchNotes
from butterbot.features.patchnotes.repository import PatchNoteRepository
from butterbot.features.patchnotes.service import PatchNoteService
from tests.fakes import FakeBot, FakeInteraction, press

TEXT = """# Changelog

Intro text.

## 2.1.0 - 2026-12-12

The lottery
update.

### New
- 🎟️ `/lottery` shows a public panel,
  with every ticket bought.

### Fixed
- 🔇 `/mute` works again.

## 2.0.0 - 2026-12-11

### Changed
- 🔒 Errors are private.
"""


def release(version: str, day: int = 11) -> Release:
    return Release(version, date(2026, 12, day), {"New": [f"Thing in {version}"]})


# ---------------- The file ----------------


def test_the_repos_changelog_is_valid():
    """Fails a PR whose CHANGELOG.md entry doesn't follow the format."""
    releases = changelog.load()
    assert releases, "CHANGELOG.md has no releases"


def test_parse_reads_versions_sections_and_wrapped_lines():
    newest, older = changelog.parse(TEXT)
    assert newest.version == "2.1.0" and newest.released == date(2026, 12, 12)
    assert newest.changes == {
        "New": ["🎟️ `/lottery` shows a public panel, with every ticket bought."],
        "Fixed": ["🔇 `/mute` works again."],
    }
    assert older.changes == {"Changed": ["🔒 Errors are private."]}
    assert newest.summary == "The lottery update." and older.summary == ""


@pytest.mark.parametrize(
    "text",
    [
        "## 2.1 - 2026-12-12\n### New\n- x",  # not major.minor.patch
        "## 2.1.0\n### New\n- x",  # no date
        "## 2.1.0 - 2026-12-12\n### Misc\n- x",  # unknown section
        "## 2.1.0 - 2026-12-12\n- x",  # a change outside a section
        "## 2.1.0 - 2026-12-12\n### New\n",  # no changes
        "## 2.0.0 - 2026-12-12\n### New\n- x\n## 2.1.0 - 2026-12-11\n### New\n- y",
        "## 2.1.0 - 2026-12-10\n### New\n- x\n## 2.0.0 - 2026-12-11\n### New\n- y",
        "## 2.1.0 - 2026-12-12\n### New\nnot a bullet",
        "## 2.1.0 - 2026-02-30\n### New\n- x",  # no such day
        "## 2.1.0 - 2026-12-12\n### New\n### Fixed\n- x",  # an empty section
        "## 2.1.0 - 2026-12-12\n### New\n- x\n\n  stray paragraph",
    ],
)
def test_parse_rejects_a_malformed_changelog(text):
    with pytest.raises(ChangelogError):
        changelog.parse(text)


def test_release_text_lists_sections_in_order():
    newest, _ = changelog.parse(TEXT)
    text = rules.release_text(newest)
    assert text.index("✨ New") < text.index("🐛 Fixed")
    assert "- 🔇 `/mute` works again." in text
    assert text.startswith("The lottery update.")


# ---------------- Announcing ----------------


def service(db, releases, branch=None) -> PatchNoteService:
    return PatchNoteService(
        PatchNoteRepository(db),
        load=lambda: releases,
        branch_under_test=lambda: branch,
    )


async def announce(s: PatchNoteService) -> list[str]:
    """What a start posts: each release, recorded once posted."""
    posted = []
    for r in await s.to_announce():
        posted.append(r.version)
        await s.announced(r)
    return posted


async def test_the_first_run_announces_only_the_newest(db):
    s = service(db, [release("2.1.0"), release("2.0.0")])
    assert await announce(s) == ["2.1.0"]
    assert await announce(s) == []  # and never again


async def test_new_versions_are_announced_once_oldest_first(db):
    await announce(service(db, [release("2.0.0")]))
    s = service(db, [release("2.2.0"), release("2.1.0"), release("2.0.0")])
    assert await announce(s) == ["2.1.0", "2.2.0"]
    assert await announce(s) == []


async def test_a_version_older_than_the_newest_announced_is_never_posted(db):
    """e.g. the database was restored from before 2.1.0 was announced."""
    await announce(service(db, [release("2.2.0"), release("2.1.0")]))
    s = service(db, [release("2.2.0"), release("2.1.0"), release("2.0.0")])
    assert await announce(s) == []


async def test_a_branch_under_test_announces_nothing_until_main(db):
    await announce(service(db, [release("2.0.0")]))
    both = [release("2.1.0"), release("2.0.0")]
    assert await announce(service(db, both, branch="feat/x")) == []
    assert await announce(service(db, both)) == ["2.1.0"]


async def test_a_broken_changelog_announces_nothing(db):
    def broken():
        raise ChangelogError("line 3: nope")

    s = PatchNoteService(
        PatchNoteRepository(db), load=broken, branch_under_test=lambda: None
    )
    assert await s.to_announce() == []


class Posts:
    """The patch notes channels: what was broadcast, failing while `down`."""

    def __init__(self) -> None:
        self.titles: list[str] = []
        self.down = False

    async def broadcast(self, bot, key, embed):
        assert key == "patchnotes_channel_id"
        if self.down:
            raise RuntimeError("Discord is down")
        self.titles.append(embed.title)
        return type("Stats", (), {"sent": 1})()


async def test_startup_posts_each_new_release_once(db, monkeypatch):
    bot = FakeBot(db)
    bot.patchnotes = service(db, [release("2.0.0")])
    monkeypatch.setattr(bot.channels, "broadcast", (posts := Posts()).broadcast)
    cog = PatchNotes(bot)
    await cog.announce()
    await cog.announce()  # a second start: nothing new
    assert posts.titles == ["🛠️ Butterbot v2.0.0"]


async def test_a_failed_post_is_tried_again_at_the_next_start(db, monkeypatch):
    bot = FakeBot(db)
    await announce(service(db, [release("2.0.0")]))
    bot.patchnotes = service(db, [release("2.2.0"), release("2.1.0"), release("2.0.0")])
    monkeypatch.setattr(bot.channels, "broadcast", (posts := Posts()).broadcast)
    posts.down = True
    await PatchNotes(bot).announce()  # logged, not raised
    posts.down = False
    await PatchNotes(bot).announce()
    assert posts.titles == ["🛠️ Butterbot v2.1.0", "🛠️ Butterbot v2.2.0"]


# ---------------- /patchnotes ----------------


@pytest.fixture
def cog(db):
    bot = FakeBot(db)
    bot.patchnotes = service(db, [release("2.1.0", 12), release("2.0.0")])
    return PatchNotes(bot)


async def test_patchnotes_opens_on_the_newest_and_pages_back(cog):
    await cog.patchnotes.callback(cog, i := FakeInteraction())
    [reply] = i.sent
    assert reply["embed"].title.endswith("v2.1.0")
    await press(reply["view"], "Next", p := FakeInteraction())
    assert p.edits[0]["embed"].title.endswith("v2.0.0")


async def test_patchnotes_opens_the_chosen_version(cog):
    await cog.patchnotes.callback(cog, i := FakeInteraction(), "v2.0.0")
    [reply] = i.sent
    assert reply["embed"].title.endswith("v2.0.0")
    assert reply["view"].next_button.disabled  # the oldest


async def test_a_version_can_be_typed_with_a_capital_v(cog):
    await cog.patchnotes.callback(cog, i := FakeInteraction(), "V2.0.0")
    assert i.sent[0]["embed"].title.endswith("v2.0.0")


async def test_an_unknown_version_is_refused_privately(cog):
    await cog.patchnotes.callback(cog, i := FakeInteraction(), "9.9.9")
    [refusal] = i.sent
    assert refusal["ephemeral"] and "2.1.0" in refusal["embed"].description


async def test_version_autocomplete_lists_newest_first(cog):
    choices = await cog.version_autocomplete(FakeInteraction(), "2.")
    assert [c.value for c in choices] == ["2.1.0", "2.0.0"]
