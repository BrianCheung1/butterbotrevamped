"""The bot's own (application) emojis: custom icons that work in every server
and DM, up to 2,000 of them, apart from each server's emoji slots.

Each feature keeps its images as PNGs in a folder, named as the emoji will be
(agent_jett.png -> :agent_jett:), and calls `load(bot, folder)` once the bot
has logged in: images not uploaded yet are uploaded, and every emoji the bot
has becomes available through `get(name)`. Until then (or if an upload
failed) `get` returns "", so text always reads without the icon."""

from pathlib import Path

import discord

from butterbot.core.logger import setup_logger

logger = setup_logger("AppEmojis")

_found: dict[str, str] = {}  # name -> "<:name:id>"


def get(name: str) -> str:
    """The emoji as message text ("<:agent_jett:123>"), or "" if it isn't
    loaded."""
    return _found.get(name, "")


def labelled(icon: str, text: str) -> str:
    """ "<icon> text", or just the text when there's no icon."""
    return f"{icon} {text}" if icon else text


def as_emoji(icon: str) -> discord.PartialEmoji | None:
    """The emoji for a button or menu option (None without one)."""
    return discord.PartialEmoji.from_str(icon) if icon else None


async def load(bot, folder: Path) -> int:
    """Make every emoji the bot has available, uploading the PNGs in `folder`
    it doesn't have yet. Returns how many were uploaded. An upload that fails
    is logged and skipped (it's tried again next start)."""
    emojis = await bot.fetch_application_emojis()
    _found.update({e.name: str(e) for e in emojis})
    uploaded = 0
    for path in sorted(folder.glob("*.png")):
        if path.stem in _found:
            continue
        try:
            emoji = await bot.create_application_emoji(
                name=path.stem, image=path.read_bytes()
            )
        except (discord.HTTPException, OSError) as e:
            logger.warning(f"Couldn't upload the {path.stem} emoji: {e}")
            continue
        _found[emoji.name] = str(emoji)
        uploaded += 1
    if uploaded:
        logger.info(f"Uploaded {uploaded} emojis from {folder.name}/")
    return uploaded
