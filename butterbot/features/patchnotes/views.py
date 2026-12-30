"""A release as a card, and /patchnotes: a list of versions to pick from."""

from datetime import UTC, datetime, time

import discord

from butterbot.core import embeds, lasting, layout
from butterbot.core.changelog import Release
from butterbot.core.embeds import Color
from butterbot.core.pagination import clamp, page_count
from butterbot.features.patchnotes import rules

PER_PAGE = 10  # versions on one page of the list


def released_at(release: Release) -> str:
    """The release day as a Discord date. Noon UTC is the same day in every
    reader's time zone."""
    return embeds.date(datetime.combine(release.released, time(12), tzinfo=UTC))


def release_items(release: Release) -> list[discord.ui.Item]:
    """A release's card items: the version, its day, then what changed."""
    return [
        layout.heading(f"🛠️ Butterbot v{release.version}"),
        layout.text(f"Released {released_at(release)}"),
        layout.divider(),
        layout.text(rules.release_text(release)),
    ]


def release_card(release: Release) -> layout.Still:
    """The post announcing a release in every patch notes channel."""
    return layout.Still(layout.card(*release_items(release), color=Color.SUCCESS))


NOTES_KEY = "patchnotes"  # /patchnotes' lasting screen (decision 0015)
NOTES_HINT = "Run `/patchnotes` yourself."


def list_state(page: int) -> str:
    return f"l.{page}"


def read_state(version: str) -> str:
    return f"r.{version}"


def notes_post(
    releases: list[Release], owner: int, state: str, current: str | None = None
) -> layout.Post:
    """/patchnotes: the list of versions, newest first, with a menu to open
    one ("l.<page>"); an open version ("r.<version>") has Newer / Older
    buttons and a way back to the list. Lasting: every click draws it again,
    also after a restart. A version no longer listed opens the list."""
    kind, _, value = state.partition(".")
    versions = [r.version for r in releases]
    if kind == "r" and value in versions:
        return _release_post(releases, versions.index(value), owner)
    pages = page_count(len(releases), PER_PAGE)
    page = clamp(layout.page_number(value), pages)
    shown = releases[page * PER_PAGE : (page + 1) * PER_PAGE]
    options = [
        discord.SelectOption(
            label=f"v{r.version}",
            value=read_state(r.version),
            description=embeds.clip(r.summary, 100),
        )
        for r in shown
    ]
    menu = lasting.menu(NOTES_KEY, owner, "m", options, "Read a version…")
    items = [layout.heading("🛠️ Patch notes")]
    if current:
        items.append(layout.text(f"Butterbot is on **v{current}**."))
    items.append(
        layout.text(
            "\n\n".join(
                f"**v{r.version}** • {released_at(r)}\n{r.summary}" for r in shown
            )
        )
    )
    items.append(layout.row(menu))  # the menu picks what the card shows: inside it
    if pages > 1:
        items.append(layout.small(f"Page {page + 1}/{pages}"))
    nav = lasting.pages(NOTES_KEY, owner, page, pages, list_state)
    return layout.Post(layout.card(*items), *([layout.row(*nav)] if pages > 1 else []))


def _release_post(releases: list[Release], index: int, owner: int) -> layout.Post:
    release = releases[index]
    card = layout.card(
        *release_items(release),
        layout.small(f"Version {index + 1} of {len(releases)} • newest first"),
        color=Color.SUCCESS,
    )
    buttons = [
        lasting.button(NOTES_KEY, owner, "a", list_state(index // PER_PAGE),
                       "All versions", emoji="📜")
    ]  # fmt: skip
    for slot, label, emoji, step in (("w", "Newer", "◀️", -1), ("o", "Older", "▶️", 1)):
        target = index + step
        inside = 0 <= target < len(releases)
        to = releases[target if inside else index].version
        buttons.append(
            lasting.button(NOTES_KEY, owner, slot, read_state(to), label,
                           emoji=emoji, disabled=not inside)
        )  # fmt: skip
    return layout.Post(card, layout.row(*buttons))
