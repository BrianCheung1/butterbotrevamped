"""CHANGELOG.md: the player-facing changes in each released version.

    ## 1.18.0 - 2026-12-12
    One line that sums it up, for the list in /patchnotes.

    ### New
    - 🎟️ `/lottery` shows a public panel.
    ### Fixed
    - 🔇 `/mute` works again.

Newest first. The minor number goes up for new things or changes, the patch
number for fix-only releases. Internal work (tests, refactors) isn't listed.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from butterbot.core import git

PATH = Path(__file__).resolve().parents[2] / "CHANGELOG.md"
SECTIONS = ("New", "Changed", "Fixed", "Removed")
RELEASE = re.compile(r"^## v?(\d+\.\d+\.\d+)\s+[-–—]\s+(\d{4}-\d{2}-\d{2})\s*$")
SECTION = re.compile(r"^### (.+?)\s*$")
BULLET = re.compile(r"^[-*] (.+)$")


class ChangelogError(ValueError):
    """The file doesn't follow the format; the message names the line."""


@dataclass(frozen=True)
class Release:
    version: str  # '1.18.0'
    released: date
    changes: dict[str, list[str]] = field(default_factory=dict)  # section: lines
    summary_lines: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        """The line between the version and its first section."""
        return " ".join(self.summary_lines)

    @property
    def key(self) -> tuple[int, ...]:
        return tuple(int(n) for n in self.version.split("."))


def parse(text: str) -> list[Release]:
    """Every release, newest first. Raises ChangelogError on a malformed file."""
    releases: list[Release] = []
    section: list[str] | None = None
    in_bullet = False  # the previous line was part of a bullet
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        if line.startswith("## "):
            match = RELEASE.match(line)
            if not match:
                raise ChangelogError(f"line {number}: expected '## 1.2.3 - YYYY-MM-DD'")
            version, day = match.groups()
            try:
                released = date.fromisoformat(day)
            except ValueError:
                raise ChangelogError(f"line {number}: {day} isn't a date") from None
            releases.append(Release(version, released))
            section = None
        elif line.startswith("### "):
            name = SECTION.match(line).group(1)
            if not releases or name not in SECTIONS:
                raise ChangelogError(
                    f"line {number}: a section is one of {', '.join(SECTIONS)}, "
                    "under a release"
                )
            section = releases[-1].changes.setdefault(name, [])
        elif match := BULLET.match(line):
            if section is None:
                raise ChangelogError(f"line {number}: a change goes under a section")
            section.append(match.group(1).strip())
            in_bullet = True
            continue
        elif line[:1].isspace() and in_bullet:
            section[-1] += " " + line.strip()  # a wrapped bullet
            continue
        elif line and releases and section is None:
            releases[-1].summary_lines.append(line.strip())
        elif line and releases:
            raise ChangelogError(f"line {number}: expected a '- change' bullet")
        in_bullet = False
    _check(releases)
    return releases


def _check(releases: list[Release]) -> None:
    for newer, older in zip(releases, releases[1:]):
        if newer.key <= older.key:
            raise ChangelogError(f"{newer.version} must be newer than {older.version}")
        if newer.released < older.released:
            raise ChangelogError(f"{newer.version} is dated before {older.version}")
    for release in releases:
        if not release.summary:
            raise ChangelogError(f"{release.version} needs a one-line summary")
        if not release.changes:
            raise ChangelogError(f"{release.version} lists no changes")
        for name, lines in release.changes.items():
            if not lines:
                raise ChangelogError(f"{release.version}: {name} lists no changes")


def load(path: Path = PATH) -> list[Release]:
    """The releases in CHANGELOG.md; [] when the file is missing."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    return parse(text)


def released_version() -> str | None:
    """The version players are running, e.g. '1.17.0'. None on a branch under
    test, whose newest version isn't released until it reaches main. Runs git:
    main.py calls it once at startup and keeps it as `bot.version`."""
    return None if git.branch_under_test() else current_version()


def current_version(path: Path = PATH) -> str | None:
    """The newest version, e.g. '1.18.0'; None without a changelog."""
    try:
        releases = load(path)
    except ChangelogError:
        return None
    return releases[0].version if releases else None
