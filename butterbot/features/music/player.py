"""One server's music: the voice connection, the queue, the song playing, its
volume and timer. The cog keeps one Player per server while the bot is in a
voice channel there.

discord.py plays a song in its own thread and calls `after` when it ends (or
is skipped); that hops back onto the event loop to start the next one. Every
change calls `on_change`, which redraws the panel."""

import asyncio
import time
from collections.abc import Awaitable, Callable

import discord

from butterbot.core import background
from butterbot.core.logger import setup_logger
from butterbot.core.notice import Notice
from butterbot.features.music import rules
from butterbot.features.music.api import LookupFailed, Songs
from butterbot.features.music.rules import Track

logger = setup_logger("Music")

# Reconnect when YouTube drops a long stream, instead of ending the song early.
BEFORE = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 -nostdin"


def ffmpeg_source(url: str, volume: int) -> discord.PCMVolumeTransformer:
    """The song as audio discord.py can send, with a volume it can change live."""
    audio = discord.FFmpegPCMAudio(url, before_options=BEFORE, options="-vn")
    return discord.PCMVolumeTransformer(audio, volume=volume / 100)


def place(queue: list[Track], track: Track) -> int:
    """The song's place in the queue (1 is next), or 0 when it isn't there.
    By identity: the same song queued twice is two entries."""
    return next((i for i, t in enumerate(queue, 1) if t is track), 0)


class Player:
    def __init__(
        self,
        voice: discord.VoiceClient,
        songs: Songs,
        on_change: Callable[[], Awaitable[None]],
        *,
        make_source=ffmpeg_source,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.voice = voice
        self.songs = songs
        self.on_change = on_change
        self.make_source = make_source
        self.clock = clock
        self.queue: list[Track] = []
        self.current: Track | None = None
        self.volume = rules.VOLUME_START
        self.notice: Notice | None = None  # the last thing that happened
        self.stopped = False  # left the voice channel: nothing more plays
        self._source = None
        self._started = 0.0  # clock() when the song started, pauses left out
        self._paused_at: float | None = None
        self._loop = asyncio.get_running_loop()
        self._advancing = asyncio.Lock()

    # ---- what the panel shows ----

    @property
    def paused(self) -> bool:
        return self._paused_at is not None

    def elapsed(self) -> float:
        if self.current is None:
            return 0.0
        now = self._paused_at if self._paused_at is not None else self.clock()
        return now - self._started

    def left(self) -> float:
        """Seconds until the song ends (as if it plays on unpaused)."""
        return max(self.current.seconds - self.elapsed(), 0) if self.current else 0

    # ---- changes ----

    async def add(self, track: Track) -> int:
        """Queue a song; it starts at once when nothing is playing. Returns its
        place: 0 when it plays now, else its place in the queue."""
        self.queue.append(track)
        # While the next song is loading (_advance holds the lock), this one
        # simply waits its turn in the queue.
        if self.current is None and not self._advancing.locked():
            await self._advance()
            if self.current is track:
                return 0
        else:
            await self.on_change()
        return place(self.queue, track)

    async def skip(self, by: str, track: Track) -> None:
        """Skip `track` if it's still the one playing (a second click on the
        same Skip mustn't skip the song after it)."""
        if self.current is None or self.current is not track:
            return
        self.notice = Notice.info(f"⏭️ {by} skipped **{self.current.title}**")
        self.voice.stop()  # discord.py calls _ended, which plays the next one

    async def toggle_pause(self, by: str) -> None:
        if self.current is None:
            return
        if self.paused:
            self._started += self.clock() - self._paused_at
            self._paused_at = None
            self.voice.resume()
            self.notice = Notice.info(f"▶️ {by} resumed")
        else:
            self._paused_at = self.clock()
            self.voice.pause()
            self.notice = Notice.info(f"⏸️ {by} paused")
        await self.on_change()

    async def set_volume(self, volume: int, by: str) -> None:
        self.volume = volume
        if self._source is not None:
            self._source.volume = volume / 100
        self.notice = Notice.info(f"🔊 {by} set the volume to {volume}%")
        await self.on_change()

    async def stop(self, why: Notice) -> None:
        """Clear the queue and leave the voice channel."""
        if self.stopped:
            return
        self.stopped = True
        self.queue.clear()
        self.current = None
        self.notice = why
        self.voice.stop()
        try:
            await self.voice.disconnect(force=True)
        except Exception as e:  # already gone: nothing else to do
            logger.warning(f"Music: leaving the voice channel failed: {e}")
        await self.on_change()

    # ---- playing ----

    async def _advance(self) -> None:
        """Play the next queued song (skipping any it can't get), or
        nothing when the queue is empty."""
        async with self._advancing:
            while not self.stopped:
                if self.voice.is_playing() or self.voice.is_paused():
                    break  # a song is already on (a second call raced this one)
                self.current = None  # loading the next one
                if not self.queue:
                    self.current = None
                    self._source = None
                    self._paused_at = None
                    break
                track = self.queue.pop(0)
                try:
                    url = await self.songs.stream(track)
                    if self.stopped:  # stopped while the link loaded
                        break
                    source = self.make_source(url, self.volume)
                    self.voice.play(source, after=self._ended)
                except (LookupFailed, discord.ClientException) as e:
                    self.notice = Notice.failure(f"Skipped **{track.title}**: {e}")
                    continue
                self.current, self._source = track, source
                self._started, self._paused_at = self.clock(), None
                break
        await self.on_change()

    def _ended(self, error: Exception | None) -> None:
        """discord.py's player thread: the song ended or was skipped."""
        if error is not None:
            logger.warning(f"Music: a song stopped with an error: {error}")
        if self.stopped:
            return
        self._loop.call_soon_threadsafe(
            lambda: background.run(self._advance(), "Music next song")
        )
