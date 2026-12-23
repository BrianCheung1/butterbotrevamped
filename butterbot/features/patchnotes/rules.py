"""Which releases to announce, and how a release reads. No Discord here."""

from butterbot.core.changelog import SECTIONS, Release

ICONS = {"New": "✨", "Changed": "🔧", "Fixed": "🐛", "Removed": "🗑️"}
MAX_TEXT = 3800  # leaves room for the card's heading and footnote in 4000


def to_announce(releases: list[Release], announced: set[str]) -> list[Release]:
    """Releases newer than the newest one announced, oldest first.

    The first time (nothing announced) only the newest: the older ones were
    released before announcements were automatic. A version older than the
    newest announced (e.g. after restoring an old database) is never posted.
    """
    known = [r.key for r in releases if r.version in announced]
    if not announced or not known:
        return releases[:1]
    return [r for r in reversed(releases) if r.key > max(known)]


def release_text(release: Release) -> str:
    """The summary, then each section with its changes as bullets, in the
    changelog's order."""
    parts = [
        f"**{ICONS[section]} {section}**\n"
        + "\n".join(f"- {line}" for line in release.changes[section])
        for section in SECTIONS
        if release.changes.get(section)
    ]
    text = "\n\n".join([release.summary, *parts] if release.summary else parts)
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…"
