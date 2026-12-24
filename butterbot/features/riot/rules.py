"""Riot account links (/link): which account a Valorant or TFT command means.
No Discord, no database."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Found:
    """An account one game found: the Riot ID as Riot writes it, the game's own
    id for the player (Valorant's and TFT's differ) and their region there."""

    name: str
    tag: str
    puuid: str | None
    region: str | None


@dataclass(frozen=True)
class Link:
    """Someone's linked Riot account, with their saved ranks when the
    leaderboards have them (no API call)."""

    user_id: int
    name: str
    tag: str
    valorant_puuid: str | None = None
    valorant_region: str | None = None
    tft_puuid: str | None = None
    tft_region: str | None = None
    valorant_rank: str | None = None
    valorant_rr: int | None = None
    tft_rank: str | None = None
    tft_lp: int | None = None

    @property
    def riot_id(self) -> str:
        return f"{self.name}#{self.tag}"


def clean(name: str | None, tag: str | None) -> tuple[str, str]:
    """A typed name and tag, tidied: "@name" and "#tag" work, and so does
    the whole "name#tag" typed in the name box."""
    name = (name or "").strip().lstrip("@").strip()
    tag = (tag or "").strip().lstrip("#").strip()
    if "#" in name and not tag:
        name, _, tag = (part.strip() for part in name.partition("#"))
    return name, tag


@dataclass(frozen=True)
class Pick:
    """What a command with an optional name and tag does: look up `name#tag`,
    or (form) ask for the account in a form filled with what was typed, its
    "Save as my account" box ticked when `save`. `linked`: it's the caller's
    own link, so a renamed account can be followed."""

    name: str = ""
    tag: str = ""
    form: bool = False
    save: bool = False
    linked: bool = False


def pick(name: str | None, tag: str | None, link: Link | None) -> Pick:
    name, tag = clean(name, tag)
    if name and tag:
        return Pick(name, tag)
    if not name and not tag and link is not None:
        return Pick(link.name, link.tag, linked=True)
    # Nothing typed and no link, or half a Riot ID: the form asks for the rest.
    return Pick(name, tag, form=True, save=link is None)


def chosen(found: dict[str, Found], order: tuple[str, ...]) -> Found | None:
    """The account to show: the first game's in `order` that found it."""
    return next((found[g] for g in order if g in found), None)
