"""Music: the queue's limits, who may do what, and how times are shown. No Discord
and no database."""

import re
from dataclasses import dataclass

QUEUE_LIMIT = 50  # songs waiting, the playing one not counted
PER_PERSON = 10  # songs one person may have waiting
MAX_SECONDS = 15 * 60  # the longest song that can be queued
IDLE_SECONDS = 3 * 60  # leave after this long alone or with nothing to play
VOLUME_START = 50  # percent
VOLUME_STEP = 10
VOLUME_MIN, VOLUME_MAX = 0, 150
UP_NEXT_SHOWN = 5  # queued songs listed on the panel
BAR_WIDTH = 16

SPOTIFY = re.compile(r"(?:open\.spotify\.com|spotify:)", re.I)
URL = re.compile(r"^https?://", re.I)
SOUNDCLOUD = re.compile(r"^https?://(?:www\.|m\.|on\.)?soundcloud\.com/", re.I)
YOUTUBE = re.compile(
    r"^https?://(?:www\.|m\.|music\.)?(?:youtube\.com|youtu\.be)/", re.I
)


@dataclass(frozen=True)
class Track:
    """One song: what was found for a search or link, and who queued it."""

    title: str
    page: str  # the song's page, for the link button and the fresh stream link
    seconds: int
    artist: str | None = None
    thumbnail: str | None = None
    live: bool = False
    source: str = "YouTube"  # or "SoundCloud"
    by_id: int = 0
    by_name: str = ""


def clock(seconds: float) -> str:
    """3:05, or 1:02:03 past an hour."""
    seconds = max(int(seconds), 0)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


def bar(elapsed: float, total: int, width: int = BAR_WIDTH) -> str:
    """1:23 ━━━━━●────── 3:33: where the song is."""
    share = min(max(elapsed / total, 0.0), 1.0) if total else 0.0
    knob = min(int(share * width), width - 1)
    line = "━" * knob + "●" + "─" * (width - knob - 1)
    return f"`{clock(elapsed)}` {line} `{clock(total)}`"


def search_refusal(query: str) -> str | None:
    """Why this /play text can't be searched yet, or None."""
    if not query.strip():
        return "Type a song name, or paste a YouTube link."
    if SPOTIFY.search(query):
        return (
            "Spotify links can't be played yet. Type the song's title and artist "
            "instead, e.g. `blinding lights the weeknd`."
        )
    if URL.match(query) and not (YOUTUBE.match(query) or SOUNDCLOUD.match(query)):
        return (
            "Only SoundCloud and YouTube links work. Or type the song's name to "
            "search for it."
        )
    return None


def add_refusal(track: Track, queued: list[Track], user_id: int) -> str | None:
    """Why this song can't join the queue, or None."""
    if track.live:
        return "Live streams can't be queued. Pick a song instead."
    if track.seconds <= 0:
        return "YouTube didn't say how long that video is, so it can't be queued."
    if track.seconds > MAX_SECONDS:
        return (
            f"**{track.title}** is {clock(track.seconds)} long: songs can be up to "
            f"{clock(MAX_SECONDS)}."
        )
    if len(queued) >= QUEUE_LIMIT:
        return f"The queue is full ({QUEUE_LIMIT} songs). Wait for a few to play."
    if sum(t.by_id == user_id for t in queued) >= PER_PERSON:
        return f"You already have {PER_PERSON} songs waiting. Let some play first."
    return None


def may_skip(track: Track, user_id: int, is_mod: bool) -> bool:
    """Whoever queued the song, or a mod."""
    return is_mod or track.by_id == user_id


def louder(volume: int) -> int:
    return min(volume + VOLUME_STEP, VOLUME_MAX)


def quieter(volume: int) -> int:
    return max(volume - VOLUME_STEP, VOLUME_MIN)
