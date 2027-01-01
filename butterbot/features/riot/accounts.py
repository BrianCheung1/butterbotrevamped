"""The account a /valorant or /tft command shows when its name and tag are
optional: the one typed or the caller's linked one; otherwise a private card
says how to name one."""

from collections.abc import Awaitable, Callable

import discord

from butterbot.core.logger import setup_logger
from butterbot.features.riot import rules
from butterbot.features.riot.rules import Link
from butterbot.features.riot.service import LinkService
from butterbot.features.riot.views import account_hint

logger = setup_logger("Riot")

# run(interaction, name, tag, region, link): look the account up and answer.
# `link` is the caller's own link when that's what's shown (a renamed
# account can then be followed), else None.
Run = Callable[[discord.Interaction, str, str, str | None, Link | None], Awaitable]


async def with_account(
    interaction: discord.Interaction,
    links: LinkService,
    game: str,
    name: str | None,
    tag: str | None,
    region: str | None,
    run: Run,
    command: str,
) -> None:
    """Run the lookup for the account to show: the one typed, or the
    caller's link. When it can't tell which (nothing typed and no link, or
    half a Riot ID), a private card says how to name one in `command`
    ("/valorant stats") or link yours."""
    link = await links.get(interaction.user.id)
    choice = rules.pick(name, tag, link)
    if choice.ask:
        view = account_hint(command, choice.name, choice.tag, link is not None)
        await interaction.response.send_message(view=view, ephemeral=True)
        return
    if choice.linked:
        region = region or getattr(link, f"{game}_region")
    await run(
        interaction,
        choice.name,
        choice.tag,
        region,
        link if choice.linked else None,
    )


async def following(
    lookup: Callable[[str, str], Awaitable],
    name: str,
    tag: str,
    puuid: str | None,
    renamed: Callable[[str], Awaitable[tuple[str, str] | None]],
    missing: type[Exception],
):
    """lookup(name, tag). For a linked account (its game's `puuid`) that Riot
    no longer knows by that Riot ID (`missing` raised), the account renamed:
    look its new Riot ID up instead."""
    try:
        return await lookup(name, tag)
    except missing:
        new = await renamed(puuid) if puuid else None
        if new is None or new == (name, tag):
            raise
        logger.info(f"[RIOT] {name}#{tag} is now {new[0]}#{new[1]}")
        return await lookup(*new)
