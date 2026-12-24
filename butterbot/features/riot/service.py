"""Linking Discord users to Riot accounts (decision 0010). The games plug in:
the Valorant and TFT cogs each register how they find an account and show a
linked player's stats, so this feature never imports theirs."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace

import discord

from butterbot.features.riot import rules
from butterbot.features.riot.repository import LinkRepository
from butterbot.features.riot.rules import Found, Link

GAMES = ("valorant", "tft")  # the Riot ID shown is the first of these that found it
LABELS = {"valorant": "Valorant", "tft": "TFT"}


class LinkError(Exception):
    """Linking didn't work; the text is for the player."""


@dataclass(frozen=True)
class Game:
    # The account in this game, None if there's no such player there; raises
    # LinkError when the game can't tell (rate limit, API down, not set up).
    find: Callable[[str, str, str | None], Awaitable[Found | None]]
    # Show a linked player's stats as a reply to this interaction.
    open: Callable[[discord.Interaction, Link], Awaitable[None]]


class LinkService:
    def __init__(self, repo: LinkRepository) -> None:
        self.repo = repo
        self.games: dict[str, Game] = {}

    def register(self, key: str, game: Game) -> None:
        self.games[key] = game

    def forget(self, key: str) -> None:
        self.games.pop(key, None)

    async def get(self, user_id: int) -> Link | None:
        return await self.repo.get(user_id)

    async def find(
        self, user_id: int, name: str, tag: str, region: str | None = None
    ) -> Link:
        """The link this Riot ID would make, if any game finds the account
        (each saves it to its leaderboard); nothing is linked yet. A game that
        can't answer now fills itself in on that player's first lookup."""
        name, tag = rules.clean(name, tag)
        if not name or not tag:
            raise LinkError("Type the whole Riot ID: the name and the tag.")
        found, problems = {}, []
        for key in GAMES:
            if (game := self.games.get(key)) is None:
                continue
            try:
                if (account := await game.find(name, tag, region)) is not None:
                    found[key] = account
            except LinkError as e:
                problems.append(str(e))
        shown = rules.chosen(found, GAMES)
        if shown is None:
            raise LinkError(
                problems[0]
                if problems
                else f"**{name}#{tag}** wasn't found. Check the name and tag."
            )
        val, tft = found.get("valorant"), found.get("tft")
        return Link(
            user_id, shown.name, shown.tag,
            val and val.puuid, val and val.region, tft and tft.puuid, tft and tft.region,
        )  # fmt: skip

    async def link(
        self, user_id: int, name: str, tag: str, region: str | None = None
    ) -> Link:
        """Link the account (replacing any old link), with its saved ranks."""
        await self.repo.save(await self.find(user_id, name, tag, region))
        return await self.repo.get(user_id)

    async def save(self, link: Link) -> None:
        """Save a link as it is (/player's fix, and its undo)."""
        await self.repo.save(link)

    async def unlink(self, user_id: int) -> Link | None:
        """Remove the link (leaderboards and saved games stay); the old one."""
        old = await self.repo.get(user_id)
        if old is not None:
            await self.repo.delete(user_id)
        return old

    async def seen(self, link: Link, key: str, account: Found) -> None:
        """A game looked the linked account up: keep its Riot ID (renamed
        accounts follow) and this game's id and region, if they changed."""
        changes = {"name": account.name, "tag": account.tag}
        changes[f"{key}_puuid"] = account.puuid or getattr(link, f"{key}_puuid")
        changes[f"{key}_region"] = account.region or getattr(link, f"{key}_region")
        if any(getattr(link, k) != v for k, v in changes.items()):
            await self.repo.save(replace(link, **changes))

    async def open(
        self,
        key: str,
        interaction: discord.Interaction,
        user_id: int,
        who: str = "This player",
    ) -> str | None:
        """Show this user's linked stats in a game; the refusal text if not."""
        link = await self.repo.get(user_id)
        if link is None:
            return f"{who} hasn't linked a Riot account yet (`/link`)."
        if (game := self.games.get(key)) is None:
            return f"{LABELS[key]} isn't set up on this bot."
        await game.open(interaction, link)
        return None
