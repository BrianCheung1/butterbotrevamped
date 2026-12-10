"""Keeps the reason the bot crashed, so the next start can report it.

When the bot dies, it can't post anything. main() saves the traceback to a
file instead, and the error log posts it when the bot is back.
"""

import os

CRASH_FILE = os.path.join(
    os.path.realpath(os.path.dirname(__file__)),
    "..",
    "..",
    "database",
    "last_crash.txt",
)
LIMIT = 4000  # characters kept: the end of the traceback matters most


def save_crash(text: str, path: str = CRASH_FILE) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text[-LIMIT:])
    except OSError:
        pass  # nothing more we can do while crashing


def take_crash(path: str = CRASH_FILE) -> str | None:
    """The saved crash reason, removed so it's reported once. None if there's none."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read().strip()
        os.remove(path)
    except OSError:
        return None
    return text or None
