"""Finding songs on YouTube, or SoundCloud when YouTube refuses, through
yt-dlp (decision 0014).

yt-dlp is blocking and slow (1-3 s a lookup), so every call runs in a thread,
at most LOOKUPS at a time so a burst of /play can't pile threads up on the
server. A song's stream link expires after a few hours, so it's fetched right
before the song plays (`stream`), never when it's queued."""

import asyncio
import os
from pathlib import Path

from butterbot.core.logger import setup_logger
from butterbot.features.music import rules
from butterbot.features.music.rules import Track

logger = setup_logger("Music")

LOOKUPS = 2  # yt-dlp lookups running at once
SOUNDCLOUD_TRIES = 5  # SoundCloud results tried, past locked tracks and previews
# SoundCloud's results as a list of links, all SOUNDCLOUD_TRIES of them (OPTIONS
# keeps one, so a playlist link plays only its first video).
LISTING = {"extract_flat": True, "playlistend": SOUNDCLOUD_TRIES}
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

    def __init__(self, message: str, *, blocked: bool = False) -> None:
        super().__init__(message)
        self.blocked = blocked  # YouTube refused the bot, not this song


class Songs:
    """Finds songs on YouTube, and on SoundCloud when YouTube refuses a
    search (it blocks servers like ours on and off, decision 0014)."""

    def __init__(self) -> None:
        self._turns = asyncio.Semaphore(LOOKUPS)

    async def find(self, query: str) -> Track:
        """The first YouTube result for a search, or the video a link points at
        (who queued it is filled in by the cog). A search YouTube won't answer
        is looked up on SoundCloud instead; a link can't be."""
        if rules.URL.match(query):
            return await self._youtube(query)
        try:
            return await self._youtube(query)
        except LookupFailed as refused:
            found = await self._soundcloud(query)
            if found is not None:
                return found
            if refused.blocked:
                raise LookupFailed(
                    "YouTube is refusing the bot right now, and SoundCloud has "
                    f"nothing playable for **{query[:80]}**. Try another song, or "
                    "try again later.",
                    blocked=True,
                ) from refused
            raise

    async def stream(self, track: Track) -> str:
        """A fresh audio link for the song, good for a few hours."""
        info = await self._extract(track.page, track.source)
        url = info.get("url")
        if not url:
            raise LookupFailed(f"{track.source} gave no audio for **{track.title}**.")
        return url

    async def _youtube(self, query: str) -> Track:
        info = await self._extract(query, "YouTube")
        if "entries" in info:  # a search
            entries = [e for e in info["entries"] or [] if e]
            if not entries:
                raise LookupFailed(f"Nothing on YouTube matches **{query[:80]}**.")
            info = entries[0]
        page = f"https://www.youtube.com/watch?v={info.get('id', '')}"
        return _track(info, "YouTube", page)

    async def _soundcloud(self, query: str) -> Track | None:
        """The first of SoundCloud's top results that plays in full: many big
        labels' tracks are locked (DRM) or only a 30-second preview, and
        hour-long mixes are over the limit."""
        try:
            listing = await self._extract(
                f"scsearch{SOUNDCLOUD_TRIES}:{query}", "SoundCloud", LISTING
            )
        except LookupFailed:
            return None
        links = [e.get("url") for e in listing.get("entries") or [] if e]
        for link in [url for url in links if url]:
            try:
                info = await self._extract(link, "SoundCloud")
            except LookupFailed:
                continue  # locked
            if "preview" in (info.get("format_id") or ""):
                continue
            if not 0 < (info.get("duration") or 0) <= rules.MAX_SECONDS:
                continue
            return _track(info, "SoundCloud", link)
        return None

    async def _extract(
        self, query: str, source: str, extra: dict | None = None
    ) -> dict:
        async with self._turns:
            try:
                return await asyncio.to_thread(_extract, query, extra or {})
            except Exception as e:  # yt-dlp raises its own DownloadError and more
                logger.warning(f"{source} lookup failed for {query[:80]!r}: {e}")
                raise _why(str(e), source) from e


def _track(info: dict, source: str, fallback_page: str) -> Track:
    return Track(
        title=info.get("title") or "Untitled",
        page=info.get("webpage_url") or info.get("original_url") or fallback_page,
        seconds=int(info.get("duration") or 0),
        live=bool(info.get("is_live")),
        artist=info.get("artist") or info.get("uploader") or info.get("channel"),
        thumbnail=info.get("thumbnail"),
        source=source,
    )


def _extract(query: str, extra: dict) -> dict:
    import yt_dlp  # imported on first use: it's big, and only music needs it

    with yt_dlp.YoutubeDL({**options(), **extra}) as ydl:
        return ydl.extract_info(query, download=False)


def _why(error: str, source: str) -> LookupFailed:
    """What to tell the player about a failed lookup."""
    text = error.lower()
    if "your age" in text or "age-restricted" in text or "inappropriate" in text:
        return LookupFailed("That video is age-restricted, so the bot can't play it.")
    if "sign in" in text or "not a bot" in text or "429" in text:
        return LookupFailed(
            "YouTube is refusing the bot's links right now. Type the song's name "
            "instead, and the bot will look for it on SoundCloud.",
            blocked=True,
        )
    if "drm" in text:
        return LookupFailed(f"That song is locked on {source}. Try another one.")
    if "private" in text or "unavailable" in text or "removed" in text:
        return LookupFailed("That song is private or unavailable. Try another one.")
    return LookupFailed(
        f"Couldn't get that song from {source}. Try again, or try another one."
    )
