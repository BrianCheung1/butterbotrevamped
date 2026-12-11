"""Facts about the running checkout. Every function returns None (or the safe
answer) outside a git checkout or when git fails, so callers never crash on it."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAIN_BRANCH = "main"  # what players run; other branches are tests


def run(*args: str) -> str | None:
    """A git command's output, stripped ('' when it printed nothing), or None
    when git failed or isn't there."""
    try:
        out = subprocess.run(
            ["git", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def head_commit() -> str | None:
    return run("rev-parse", "HEAD") or None


def current_branch() -> str | None:
    """'main', a test branch's name, or 'HEAD' when no branch is checked out."""
    return run("rev-parse", "--abbrev-ref", "HEAD") or None


def branch_under_test() -> str | None:
    """What the bot runs when it isn't released code: a branch's name, or a
    detached commit that isn't on main. None on main, or without git."""
    branch = current_branch()
    if branch == "HEAD":  # detached: released if main already has this commit
        on_main = run("merge-base", "--is-ancestor", "HEAD", f"origin/{MAIN_BRANCH}")
        commit = run("rev-parse", "--short", "HEAD")
        return None if on_main is not None else f"detached at {commit}"
    return branch if branch not in (None, MAIN_BRANCH) else None


def repo_url() -> str | None:
    """'https://github.com/owner/repo' from the origin remote, for PR links."""
    url = run("remote", "get-url", "origin") or ""
    match = re.match(r"(?:https://|git@)github\.com[/:](.+?)(?:\.git)?/?$", url)
    return f"https://github.com/{match.group(1)}" if match else None
