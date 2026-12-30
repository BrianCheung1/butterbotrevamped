"""Working out where an emote comes from and what to call it, with no Discord code."""

import io
import os
import re
import urllib.parse
from dataclasses import dataclass

from PIL import Image

CUSTOM_EMOJI = re.compile(r"<(a?):(\w+):(\d+)>")
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
MAX_BYTES = 256 * 1024  # Discord's emoji size limit


class EmoteError(Exception):
    """Why the emote can't be added. The message is shown to the user."""


@dataclass(frozen=True)
class Source:
    url: str
    name: str
    discord_emoji: bool  # Discord's CDN serves these in an uploadable format


def clean_name(name: str) -> str:
    """Discord emoji names: 2-32 letters, numbers or underscores."""
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", name.strip())[:32]
    if len(cleaned.strip("_")) < 2:
        raise EmoteError("The name needs at least 2 letters or numbers.")
    return cleaned


def _name_from_path(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0].lower()


def parse(
    emote_or_url: str | None,
    name: str | None = None,
    attachment_name: str | None = None,
    attachment_url: str | None = None,
) -> Source:
    """The image to download and the name to give it."""
    if emote_or_url:
        match = CUSTOM_EMOJI.fullmatch(emote_or_url.strip())
        if match:
            animated, original, emoji_id = match.groups()
            ext = "gif" if animated else "png"
            url = f"https://cdn.discordapp.com/emojis/{emoji_id}.{ext}"
            return Source(url, clean_name(name or original), True)

        parsed = urllib.parse.urlparse(emote_or_url.strip())
        if parsed.scheme not in ("http", "https"):
            raise EmoteError("Give a custom emoji, an image link or an upload.")
        url, path = emote_or_url.strip(), parsed.path.lower()
        discord_emoji = "/emojis/" in path and parsed.netloc.endswith(
            ("discordapp.com", "discordapp.net")
        )
        if discord_emoji and "animated=true" in parsed.query:
            # Animated Discord emojis come as .webp links; the .gif uploads.
            path = path.replace(".webp", ".gif")
            url = f"{parsed.scheme}://{parsed.netloc}{path}"
        if not path.endswith(IMAGE_TYPES):
            raise EmoteError("The link must end in .png, .jpg, .jpeg, .gif or .webp.")
        return Source(url, clean_name(name or _name_from_path(path)), discord_emoji)

    if attachment_name and attachment_url:
        if not attachment_name.lower().endswith(IMAGE_TYPES):
            raise EmoteError("The upload must be a .png, .jpg, .jpeg, .gif or .webp.")
        return Source(
            attachment_url, clean_name(name or _name_from_path(attachment_name)), False
        )

    raise EmoteError("Give a custom emoji, an image link or an upload.")


def emojis_in(text: str, reactions: list[str] = ()) -> list[str]:
    """The custom emojis in a message's text, then its reactions, each once
    (by id), as `<:name:id>`; at most 25, a menu's limit."""
    found: dict[str, str] = {}
    for source in [text, *reactions]:
        for match in CUSTOM_EMOJI.finditer(source):
            found.setdefault(match.group(3), match.group(0))
    return list(found.values())[:25]


def image_filename(data: bytes) -> str:
    """The request message's attachment name, by what the image is: GIF for
    an animated emoji, PNG or JPEG for the rest."""
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "emoji.gif"
    if data[:3] == b"\xff\xd8\xff":
        return "emoji.jpg"
    return "emoji.png"


def prepare(source: Source, data: bytes) -> bytes:
    """Convert a .webp to PNG (Discord won't take .webp) and check the size."""
    if not source.discord_emoji and source.url.lower().split("?")[0].endswith(".webp"):
        with Image.open(io.BytesIO(data)) as image:
            buffer = io.BytesIO()
            image.convert("RGBA").save(buffer, format="PNG")
            data = buffer.getvalue()
    if len(data) > MAX_BYTES:
        raise EmoteError("The image is too big. Emojis must be under 256 KB.")
    return data


@dataclass(frozen=True)
class Known:
    """A custom emoji the bot can see in one of its servers."""

    name: str
    emoji_id: int
    animated: bool
    server: str

    @property
    def code(self) -> str:
        """As Discord writes it in a message: what parse() reads."""
        return f"<{'a' if self.animated else ''}:{self.name}:{self.emoji_id}>"


SUGGESTIONS = 25  # the most an autocomplete can show


def suggestions(known: list[Known], typed: str) -> list[tuple[str, str]]:
    """(label, value) for /emote copy's emoji field: emojis whose name has
    what was typed, those starting with it first, then by name. The label
    says where each is from (an autocomplete can't show the image)."""
    typed = typed.strip().strip(":").lower()
    found = [k for k in known if typed in k.name.lower()]
    found.sort(key=lambda k: (not k.name.lower().startswith(typed), k.name.lower()))
    return [(f"{k.name} (from {k.server})"[:100], k.code) for k in found[:SUGGESTIONS]]


def clean_label(typed: str) -> str:
    """What was typed, safe to show in a reply: name characters only."""
    return re.sub(r"[^A-Za-z0-9_]", "", typed)[:32] or "that"


def by_name(known: list[Known], typed: str) -> Known | None:
    """The emoji called exactly `typed` (":pog:" or "pog"), when one has that
    name; None for no match, or several (which one would be a guess)."""
    typed = typed.strip().strip(":").lower()
    found = [k for k in known if k.name.lower() == typed]
    return found[0] if len(found) == 1 else None
