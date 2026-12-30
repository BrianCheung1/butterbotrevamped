"""Finding songs on YouTube through yt-dlp (decision 0014).

yt-dlp is blocking and slow (1-3 s a lookup), so every call runs in a thread,
at most LOOKUPS at a time so a burst of /play can't pile threads up on the
server. A song's stream link expires after a few hours, so it's fetched right
before the song plays (`stream`), never when it's queued."""

import asyncio
import os
from pathlib import Path

from butterbot.core.logger import setup_logger
from butterbot.features.music.rules import Track

logger = setup_logger("Music")

LOOKUPS = 2  # yt-dlp lookups running at once
OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": True,  # a link with &list= plays just that video
    "playlistend": 1,  # a playlist link: read only its first video
    "quiet": True,
    "no_warnings": True,
    "skip_download": True,
    "default_search": "ytsearch1",  # plain text: the first YouTube result
    "socket_timeout": 15,
}


def options() -> dict:
    """yt-dlp's options, with the YouTube account's cookies when
    YOUTUBE_COOKIES names a cookies file (decision 0014): YouTube asks servers
    like ours to "sign in to confirm you're not a bot", and the cookies sign
    the bot in. yt-dlp writes refreshed cookies back to the same file."""
    path = os.getenv("YOUTUBE_COOKIES", "").strip()
    if not path:
        return OPTIONS
    if not Path(path).is_file():
        logger.warning(f"YOUTUBE_COOKIES is set, but there's no file at {path}")
        return OPTIONS
    return {**OPTIONS, "cookiefile": path}


class LookupFailed(Exception):
    """Nothing to play: the text the player sees says why."""


class YouTube:
    def __init__(self) -> None:
        self._turns = asyncio.Semaphore(LOOKUPS)

    async def find(self, query: str) -> Track:
        """The first YouTube result for a search, or the video a link points at
        (who queued it is filled in by the cog)."""
        info = await self._extract(query)
        if "entries" in info:  # a search
            entries = [e for e in info["entries"] or [] if e]
            if not entries:
                raise LookupFailed(f"Nothing on YouTube matches **{query[:80]}**.")
            info = entries[0]
        return Track(
            title=info.get("title") or "Untitled",
            page=info.get("webpage_url")
            or info.get("original_url")
            or f"https://www.youtube.com/watch?v={info.get('id', '')}",
            seconds=int(info.get("duration") or 0),
            live=bool(info.get("is_live")),
            artist=info.get("artist") or info.get("uploader") or info.get("channel"),
            thumbnail=info.get("thumbnail"),
        )

    async def stream(self, track: Track) -> str:
        """A fresh audio link for the song, good for a few hours."""
        info = await self._extract(track.page)
        url = info.get("url")
        if not url:
            raise LookupFailed(f"YouTube gave no audio for **{track.title}**.")
        return url

    async def _extract(self, query: str) -> dict:
        async with self._turns:
            try:
                return await asyncio.to_thread(_extract, query)
            except LookupFailed:
                raise
            except Exception as e:  # yt-dlp raises its own DownloadError and more
                logger.warning(f"YouTube lookup failed for {query[:80]!r}: {e}")
                raise LookupFailed(_why(str(e))) from e


def _extract(query: str) -> dict:
    import yt_dlp  # imported on first use: it's big, and only music needs it

    with yt_dlp.YoutubeDL(options()) as ydl:
        return ydl.extract_info(query, download=False)


def _why(error: str) -> str:
    """What to tell the player about a failed lookup."""
    text = error.lower()
    if "your age" in text or "age-restricted" in text or "inappropriate" in text:
        return "That video is age-restricted, so the bot can't play it."
    if "sign in" in text or "not a bot" in text or "429" in text:
        return (
            "YouTube is refusing the bot's requests right now. Try again later; "
            "if it keeps happening, the bot owner needs to look at it."
        )
    if "private" in text or "unavailable" in text or "removed" in text:
        return "That video is private or unavailable. Try another one."
    return "Couldn't get that song from YouTube. Try again, or try another one."
