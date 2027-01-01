"""The account a /valorant or /tft command shows when its name and tag are
optional: the one typed, the caller's linked one, or one asked for in the
form (which can link it too)."""

from collections.abc import Awaitable, Callable

import discord

from butterbot.core.logger import setup_logger
from butterbot.features.riot import rules
from butterbot.features.riot.rules import Link
from butterbot.features.riot.service import LinkError, LinkService
from butterbot.features.riot.views import AccountForm, account_hint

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
    hint: str | None = None,
) -> None:
    """Run the lookup for the account to show. When it can't tell which
    (nothing typed and no link, or half a Riot ID), the form asks; with
    `hint` (the command, "/valorant stats"), a private card says how to
    name one or link yours instead."""
    link = await links.get(interaction.user.id)
    choice = rules.pick(name, tag, link)
    if not choice.form:
        if choice.linked:
            region = region or getattr(link, f"{game}_region")
        await run(
            interaction,
            choice.name,
            choice.tag,
            region,
            link if choice.linked else None,
        )
        return
    if hint is not None:
        view = account_hint(hint, choice.name, choice.tag, link is not None)
        await interaction.response.send_message(view=view, ephemeral=True)
        return

    async def submit(answered, typed_name, typed_tag, typed_region, save) -> None:
        name, tag = rules.clean(typed_name, typed_tag)
        region_used = typed_region or region
        if save:
            # Linking looks the account up first: answer within Discord's
            # 3 seconds, then link, then show it.
            await answered.response.defer(thinking=True)
            try:
                await links.link(answered.user.id, name, tag, region_used)
            except LinkError as e:  # the lookup below says why
                logger.info(f"[RIOT] {answered.user} couldn't link {name}#{tag}: {e}")
        await run(answered, name, tag, region_used, None)

    await interaction.response.send_modal(
        AccountForm(submit, choice.name, choice.tag, choice.save)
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
