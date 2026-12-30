"""Finding songs on SoundCloud, or YouTube when SoundCloud has nothing
playable, through yt-dlp (decision 0014). YouTube blocks servers like ours on
and off, so it comes second.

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
RESULTS = 5  # songs a search offers to pick from
SOUNDCLOUD_LISTED = 8  # SoundCloud results checked, past locked tracks and previews


def search_options(results: int) -> dict:
    """Options for a search's top `results` as a list, without each one's
    details. The count is needed: OPTIONS keeps one result, so a playlist
    link plays only its first video."""
    return {"extract_flat": True, "playlistend": results}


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
    """Finds songs: a search lists SoundCloud's playable results, or
    YouTube's when SoundCloud has none; a link is looked up as it is."""

    def __init__(self) -> None:
        self._turns = asyncio.Semaphore(LOOKUPS)

    async def search(self, query: str) -> list[Track]:
        """Up to RESULTS songs to pick from, with their exact names (who picks
        one is filled in by the cog)."""
        found = await self._soundcloud(query)
        if not found:
            found = await self._youtube_search(query)
        if not found:
            raise LookupFailed(
                f"Nothing playable matches **{query[:80]}** on SoundCloud or "
                "YouTube. Try other words."
            )
        return found

    async def link(self, url: str) -> Track:
        """The song a SoundCloud or YouTube link points at."""
        if rules.SOUNDCLOUD.match(url):
            info = await self._extract(url, "SoundCloud")
            if refusal := _unplayable(info):
                raise LookupFailed(refusal)
            return _track(info, "SoundCloud", url)
        info = await self._extract(url, "YouTube")
        if "entries" in info:  # a playlist link: its first video
            entries = [e for e in info["entries"] or [] if e]
            if not entries:
                raise LookupFailed("That link has no videos to play.")
            info = entries[0]
        page = f"https://www.youtube.com/watch?v={info.get('id', '')}"
        return _track(info, "YouTube", page)

    async def stream(self, track: Track) -> str:
        """A fresh audio link for the song, good for a few hours."""
        info = await self._extract(track.page, track.source)
        url = info.get("url")
        if not url:
            raise LookupFailed(f"{track.source} gave no audio for **{track.title}**.")
        return url

    async def _soundcloud(self, query: str) -> list[Track]:
        """SoundCloud's top results that play in full: many big labels'
        tracks are locked (DRM) or only a 30-second preview, and hour-long
        mixes are over the limit. Each one's details are read to know."""
        try:
            listing = await self._extract(
                f"scsearch{SOUNDCLOUD_LISTED}:{query}",
                "SoundCloud",
                search_options(SOUNDCLOUD_LISTED),
            )
        except LookupFailed:
            return []
        links = [e.get("url") for e in listing.get("entries") or [] if e]
        links = [url for url in links if url]

        async def details(url: str) -> dict | None:
            try:
                return await self._extract(url, "SoundCloud")
            except LookupFailed:
                return None  # locked

        infos = await asyncio.gather(*(details(url) for url in links))
        found = [
            _track(info, "SoundCloud", url)
            for url, info in zip(links, infos, strict=True)
            if info is not None and _unplayable(info) is None
        ]
        return found[:RESULTS]

    async def _youtube_search(self, query: str) -> list[Track]:
        """YouTube's top results: names and lengths only, which YouTube still
        gives the server. Whether one plays is known only when it starts."""
        try:
            listing = await self._extract(
                f"ytsearch{RESULTS}:{query}", "YouTube", search_options(RESULTS)
            )
        except LookupFailed:
            return []
        found = []
        for entry in [e for e in listing.get("entries") or [] if e]:
            if entry.get("live_status") == "is_live" or not entry.get("id"):
                continue
            if not 0 < (entry.get("duration") or 0) <= rules.MAX_SECONDS:
                continue
            thumbnails = entry.get("thumbnails") or []
            page = f"https://www.youtube.com/watch?v={entry['id']}"
            found.append(
                _track(
                    {
                        **entry,
                        "thumbnail": thumbnails[-1].get("url") if thumbnails else None,
                    },
                    "YouTube",
                    page,
                )
            )
        return found

    async def _extract(
        self, query: str, source: str, extra: dict | None = None
    ) -> dict:
        async with self._turns:
            try:
                return await asyncio.to_thread(_extract, query, extra or {})
            except Exception as e:  # yt-dlp raises its own DownloadError and more
                logger.warning(f"{source} lookup failed for {query[:80]!r}: {e}")
                raise _why(str(e), source) from e


def _unplayable(info: dict) -> str | None:
    """Why a SoundCloud track can't be queued, or None."""
    if "preview" in (info.get("format_id") or ""):
        return "SoundCloud only has a 30-second preview of that song."
    if not 0 < (info.get("duration") or 0) <= rules.MAX_SECONDS:
        return f"Songs can be up to {rules.clock(rules.MAX_SECONDS)} long."
    return None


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
            "YouTube is refusing the bot right now. Search the song's name "
            "instead to find it on SoundCloud.",
            blocked=True,
        )
    if "drm" in text:
        return LookupFailed(f"That song is locked on {source}. Try another one.")
    if "private" in text or "unavailable" in text or "removed" in text:
        return LookupFailed("That song is private or unavailable. Try another one.")
    return LookupFailed(
        f"Couldn't get that song from {source}. Try again, or try another one."
    )
