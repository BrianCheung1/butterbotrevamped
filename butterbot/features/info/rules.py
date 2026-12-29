"""The bot's rotating status line (its custom status under its name), with no
Discord or database code."""

from butterbot.core.embeds import money, plural

MAX_LENGTH = 128  # Discord cuts a custom status here


def status_lines(version: str | None, servers: int, jackpot: int) -> list[str]:
    """The lines the status rotates through, in order. The version line is
    left out on a branch under test (no version)."""
    lines = [
        "/help to get started",
        f"In {plural(servers, 'server')}",
        f"Tonight's jackpot: {money(jackpot)} • /lottery",
    ]
    if version:
        lines.append(f"v{version} • /patchnotes")
    return [line[:MAX_LENGTH] for line in lines]
