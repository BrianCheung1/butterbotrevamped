"""Turning pull requests into patch note lines, with no Discord or network code."""

import re

from butterbot.features.patchnotes.github import PullRequest

SECTION = re.compile(r"^#{1,6}\s*patch notes\s*$", re.IGNORECASE)
HEADING = re.compile(r"^#{1,6}\s")
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
MAX_TEXT = 4000  # leaves room in the 4096-character embed description


def has_section(body: str) -> bool:
    return any(SECTION.match(line.strip()) for line in body.splitlines())


def patch_lines(pr: PullRequest) -> list[str]:
    """Bullets under a '## Patch notes' heading in the PR description, else the title.

    The section ends at the next heading, or at the first line that isn't a
    bullet once bullets have started (e.g. a "Generated with" footer).
    """
    lines, inside = [], False
    for raw in pr.body.splitlines():
        line = raw.strip()
        if SECTION.match(line):
            inside = True
            continue
        if not inside or not line or line.startswith("<!--"):
            continue
        if HEADING.match(line):
            break
        if BULLET.match(line):
            lines.append(BULLET.sub("", line))
        elif lines:
            break
        else:
            lines.append(line)  # a plain sentence instead of bullets
    return lines or [pr.title]


def tidy(line: str) -> str:
    """Capitalise the first letter only; ';' separates items when stored."""
    line = line.strip().replace(";", ",")
    return line[:1].upper() + line[1:]


def draft_lines(prs: list[PullRequest]) -> list[str]:
    """Lines for one draft, oldest PR first, without repeats."""
    seen, result = set(), []
    for pr in sorted(prs, key=lambda p: p.merged_at):
        for line in patch_lines(pr):
            line = tidy(line)
            if line and line.lower() not in seen:
                seen.add(line.lower())
                result.append(line)
    return result


def parse_text(text: str) -> list[str]:
    """Lines typed into the edit form, one change per line, bullets optional."""
    return [tidy(BULLET.sub("", line)) for line in text.splitlines() if line.strip()]


def as_bullets(lines: list[str]) -> str:
    return "\n".join(f"- {line}" for line in lines)


def stored(changes: str) -> list[str]:
    """Lines of a saved note ('a;b;c'), capitalised without lowercasing the rest."""
    return [tidy(item) for item in changes.split(";") if item.strip()]
