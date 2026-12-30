"""Patch notes from CHANGELOG.md: the file's format, which releases are
announced (once, and only from main), and /patchnotes."""

from datetime import date

import pytest

from butterbot.core import changelog, lasting
from butterbot.core.changelog import ChangelogError, Release
from butterbot.features.channels.service import BroadcastStats
from butterbot.features.patchnotes import rules
from butterbot.features.patchnotes.cog import PatchNotes
from butterbot.features.patchnotes.repository import PatchNoteRepository
from butterbot.features.patchnotes.service import PatchNoteService
from butterbot.features.patchnotes.views import NOTES_HINT, NOTES_KEY, release_card
from tests.fakes import FakeBot, FakeInteraction, layout_text, pick, press, redrawn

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
Errors.

### Changed
- 🔒 Errors are private.
"""


def release(version: str, day: int = 11) -> Release:
    return Release(
        version,
        date(2026, 12, day),
        {"New": [f"Thing in {version}"]},
        [f"Summary of {version}"],
    )


# ---------------- The file ----------------


def test_the_repos_changelog_is_valid():
    """Fails a PR whose CHANGELOG.md entry doesn't follow the format."""
    releases = changelog.load()
    assert releases, "CHANGELOG.md has no releases"


def test_every_release_fits_on_a_card():
    """A release far over the limit is cut, so even the longest one fits in
    Discord's 4000 characters with its heading."""
    huge = Release("9.0.0", date(2026, 1, 1), {"New": ["x" * 300] * 30})
    for release in [*changelog.load(), huge]:
        release_card(release)  # raises if it's too long


def test_parse_reads_versions_sections_and_wrapped_lines():
    newest, older = changelog.parse(TEXT)
    assert newest.version == "2.1.0" and newest.released == date(2026, 12, 12)
    assert newest.changes == {
        "New": ["🎟️ `/lottery` shows a public panel, with every ticket bought."],
        "Fixed": ["🔇 `/mute` works again."],
    }
    assert older.changes == {"Changed": ["🔒 Errors are private."]}
    assert newest.summary == "The lottery update." and older.summary == "Errors."


@pytest.mark.parametrize(
    "text",
    [
        "## 2.1 - 2026-12-12\nS\n### New\n- x",  # not major.minor.patch
        "## 2.1.0\nS\n### New\n- x",  # no date
        "## 2.1.0 - 2026-12-12\nS\n### Misc\n- x",  # unknown section
        "## 2.1.0 - 2026-12-12\nS\n- x",  # a change outside a section
        "## 2.1.0 - 2026-12-12\nS\n### New\n",  # no changes
        "## 2.0.0 - 2026-12-12\nS\n### New\n- x\n## 2.1.0 - 2026-12-11\nS\n### New\n- y",
        "## 2.1.0 - 2026-12-10\nS\n### New\n- x\n## 2.0.0 - 2026-12-11\nS\n### New\n- y",
        "## 2.1.0 - 2026-12-12\nS\n### New\nnot a bullet",
        "## 2.1.0 - 2026-02-30\nS\n### New\n- x",  # no such day
        "## 2.1.0 - 2026-12-12\nS\n### New\n### Fixed\n- x",  # an empty section
        "## 2.1.0 - 2026-12-12\nS\n### New\n- x\n\n  stray paragraph",
        "## 2.1.0 - 2026-12-12\n### New\n- x",  # no summary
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
        self.refused = False  # every post refused (a 429), nothing raised

    async def broadcast(self, bot, key, embed):
        assert key == "patchnotes_channel_id"
        if self.down:
            raise RuntimeError("Discord is down")
        if self.refused:
            return BroadcastStats(failed=1)
        self.titles.append(layout_text(embed).split("\n")[0])
        return BroadcastStats(sent=1)


async def test_startup_posts_each_new_release_once(db, monkeypatch):
    bot = FakeBot(db)
    bot.patchnotes = service(db, [release("2.0.0")])
    monkeypatch.setattr(bot.channels, "broadcast", (posts := Posts()).broadcast)
    cog = PatchNotes(bot)
    await cog.announce()
    await cog.announce()  # a second start: nothing new
    assert posts.titles == ["## 🛠️ Butterbot v2.0.0"]


async def test_a_failed_post_is_tried_again_at_the_next_start(db, monkeypatch):
    bot = FakeBot(db)
    await announce(service(db, [release("2.0.0")]))
    bot.patchnotes = service(db, [release("2.2.0"), release("2.1.0"), release("2.0.0")])
    monkeypatch.setattr(bot.channels, "broadcast", (posts := Posts()).broadcast)
    posts.down = True
    await PatchNotes(bot).announce()  # logged, not raised
    posts.down = False
    await PatchNotes(bot).announce()
    assert posts.titles == ["## 🛠️ Butterbot v2.1.0", "## 🛠️ Butterbot v2.2.0"]


async def test_a_release_every_server_refused_is_tried_again(db, monkeypatch):
    """Rate limited everywhere: nothing raises, but nothing was posted."""
    bot = FakeBot(db)
    await announce(service(db, [release("2.0.0")]))
    bot.patchnotes = service(db, [release("2.2.0"), release("2.1.0"), release("2.0.0")])
    monkeypatch.setattr(bot.channels, "broadcast", (posts := Posts()).broadcast)
    posts.refused = True
    await PatchNotes(bot).announce()
    posts.refused = False
    await PatchNotes(bot).announce()
    assert posts.titles == ["## 🛠️ Butterbot v2.1.0", "## 🛠️ Butterbot v2.2.0"]


async def test_no_channel_set_anywhere_still_counts_as_announced(db, monkeypatch):
    """No server picked a channel: nothing failed, so it isn't tried again."""
    bot = FakeBot(db)
    bot.patchnotes = service(db, [release("2.0.0")])

    async def nowhere(bot, key, card):
        return BroadcastStats(no_channel=3)

    monkeypatch.setattr(bot.channels, "broadcast", nowhere)
    await PatchNotes(bot).announce()
    assert await bot.patchnotes.to_announce() == []


# ---------------- /patchnotes ----------------


def versions(count: int) -> list[Release]:
    """`count` releases, newest first: 1.<count-1>.0 down to 1.0.0."""
    return [release(f"1.{n}.0") for n in reversed(range(count))]


def make_cog(db, releases) -> PatchNotes:
    bot = FakeBot(db)
    bot.patchnotes = service(db, releases)
    cog = PatchNotes(bot)
    lasting.register(bot, NOTES_KEY, cog._notes_page, NOTES_HINT)  # as cog_load
    return cog


async def open_list(cog) -> tuple[dict, object]:
    await cog.patchnotes.callback(cog, i := FakeInteraction())
    [reply] = i.sent
    return reply, reply["view"]


def menu_values(view) -> list[str]:
    """The versions the list's menu opens ("r.1.2.0" opens 1.2.0)."""
    [menu] = [c.item for c in view.walk_children() if isinstance(c, lasting.Choose)]
    return [o.value.removeprefix("r.") for o in menu.options]


async def click(view, label: str):
    await press(view, label, i := FakeInteraction())
    return redrawn(i)


async def open_version(view, version: str):
    await pick(view, f"r.{version}", i := FakeInteraction())
    return redrawn(i)


async def test_patchnotes_lists_versions_with_their_summaries(db):
    reply, view = await open_list(make_cog(db, versions(3)))
    text = layout_text(view)
    assert text.index("v1.2.0") < text.index("v1.1.0") < text.index("v1.0.0")
    assert "Summary of 1.1.0" in text
    assert "Butterbot is on **v1.17.0**." in text  # FakeBot's version
    assert menu_values(view) == ["1.2.0", "1.1.0", "1.0.0"]
    assert not [c for c in view.walk_children() if isinstance(c, lasting.Press)]
    assert "embed" not in reply


async def test_picking_a_version_shows_the_patch_and_back_returns(db):
    _, view = await open_list(make_cog(db, versions(3)))
    await pick(view, "r.1.1.0", i := FakeInteraction())
    assert i.original_edits[0]["embed"] is None  # an old embed becomes the card
    view = redrawn(i)
    assert "Butterbot v1.1.0" in layout_text(view)
    assert "Thing in 1.1.0" in layout_text(view)
    view = await click(view, "Older")
    assert "Butterbot v1.0.0" in layout_text(view)
    [older] = [
        c.item
        for c in view.walk_children()
        if isinstance(c, lasting.Press) and c.item.label == "Older"
    ]
    assert older.disabled  # the oldest
    view = await click(view, "All versions")
    assert layout_text(view).startswith("## 🛠️ Patch notes")


async def test_a_long_list_pages_and_back_keeps_the_page(db):
    _, view = await open_list(make_cog(db, versions(12)))
    assert menu_values(view)[0] == "1.11.0" and len(menu_values(view)) == 10
    view = await click(view, "Next")
    assert menu_values(view) == ["1.1.0", "1.0.0"]
    view = await open_version(view, "1.0.0")
    view = await click(view, "All versions")
    assert menu_values(view) == ["1.1.0", "1.0.0"]  # still page 2


async def test_patchnotes_opens_the_chosen_version(db):
    cog = make_cog(db, versions(12))
    await cog.patchnotes.callback(cog, i := FakeInteraction(), "v1.0.0")
    [reply] = i.sent
    assert "Butterbot v1.0.0" in layout_text(reply["view"])
    view = await click(reply["view"], "All versions")
    assert menu_values(view) == ["1.1.0", "1.0.0"]  # its page


async def test_a_version_no_longer_listed_opens_the_list(db):
    """An old button after its version left CHANGELOG.md."""
    from butterbot.features.patchnotes.views import notes_post

    assert layout_text(notes_post(versions(2), 1, "r.0.1.0")).startswith(
        "## 🛠️ Patch notes"
    )


async def test_a_version_can_be_typed_with_a_capital_v(db):
    cog = make_cog(db, versions(2))
    await cog.patchnotes.callback(cog, i := FakeInteraction(), "V1.0.0")
    assert "Butterbot v1.0.0" in layout_text(i.sent[0]["view"])


async def test_an_unknown_version_is_refused_privately(db):
    cog = make_cog(db, versions(2))
    await cog.patchnotes.callback(cog, i := FakeInteraction(), "9.9.9")
    [refusal] = i.sent
    assert refusal["ephemeral"] and "1.1.0" in refusal["embed"].description


async def test_version_autocomplete_matches_summaries_too(db):
    cog = make_cog(db, versions(2))
    choices = await cog.version_autocomplete(FakeInteraction(), "1.")
    assert [c.value for c in choices] == ["1.1.0", "1.0.0"]
    choices = await cog.version_autocomplete(FakeInteraction(), "summary of 1.0")
    assert [c.value for c in choices] == ["1.0.0"]


async def test_a_click_while_the_changelog_cant_be_read_is_refused(db):
    cog = make_cog(db, versions(2))
    _, view = await open_list(cog)
    cog.service = service(db, [])  # CHANGELOG.md broken after a deploy
    await pick(view, "r.1.0.0", i := FakeInteraction())
    assert "can't be read" in i.followups[-1]["embed"].description
    assert not i.original_edits
