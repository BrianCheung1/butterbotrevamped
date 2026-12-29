"""The player on its own: songs added while the next one loads, the timer,
and what YouTube's answers become."""

import asyncio
from types import SimpleNamespace

import pytest

from butterbot.core.notice import Notice
from butterbot.features.music import api
from butterbot.features.music.api import LookupFailed, YouTube
from butterbot.features.music.player import Player
from butterbot.features.music.rules import Track
from tests.music.conftest import FakeVoice, settle


def song(title: str) -> Track:
    return Track(title, f"https://youtu.be/{title}", 180, by_id=1)


class SlowYouTube:
    """Each stream link waits until `release` is set."""

    def __init__(self) -> None:
        self.release = asyncio.Event()

    async def stream(self, track: Track) -> str:
        await self.release.wait()
        return f"stream:{track.title}"


async def changed() -> None:
    pass


async def test_a_song_added_while_the_next_loads_waits_its_turn():
    youtube = SlowYouTube()
    voice = FakeVoice(None)
    player = Player(voice, youtube, changed, make_source=lambda url, v: url)
    first = asyncio.create_task(player.add(song("a")))
    await settle()  # "a" is loading
    assert await player.add(song("b")) == 1  # queued, not started a second time
    youtube.release.set()
    assert await first == 0
    await settle()
    assert player.current.title == "a" and [t.title for t in player.queue] == ["b"]
    assert voice.source == "stream:a"


async def test_the_timer_leaves_out_pauses():
    now = [100.0]
    voice = FakeVoice(None)
    youtube = SimpleNamespace(stream=lambda t: _ready(f"stream:{t.title}"))
    player = Player(
        voice, youtube, changed, make_source=lambda u, v: u, clock=lambda: now[0]
    )
    await player.add(song("a"))
    now[0] = 130
    await player.toggle_pause("me")
    now[0] = 500  # paused for a long time
    assert player.elapsed() == 30 and player.left() == 150
    await player.toggle_pause("me")
    now[0] = 510
    assert player.elapsed() == 40


async def _ready(value):
    return value


async def test_find_reads_a_search_or_a_video(monkeypatch):
    video = {
        "title": "Song", "webpage_url": "https://youtu.be/x", "duration": 213,
        "uploader": "Rick", "thumbnail": "https://i.ytimg.com/x.jpg",
    }  # fmt: skip
    answers = iter(
        [{"entries": [video]}, video, {"entries": []}, {**video, "is_live": True}]
    )
    monkeypatch.setattr(api, "_extract", lambda query: next(answers))
    youtube = YouTube()
    assert (await youtube.find("song")).seconds == 213
    found = await youtube.find("https://youtu.be/x")
    assert found.artist == "Rick" and found.page == "https://youtu.be/x"
    with pytest.raises(LookupFailed, match="Nothing on YouTube matches"):
        await youtube.find("zzz")
    assert (await youtube.find("a live one")).seconds == 0  # refused as live


@pytest.mark.parametrize(
    "error, says",
    [
        ("Sign in to confirm you're not a bot", "refusing the bot's requests"),
        ("HTTP Error 429: Too Many Requests", "refusing the bot's requests"),
        ("Private video", "private or unavailable"),
        ("Sign in to confirm your age", "age-restricted"),
        ("something odd", "Couldn't get that song"),
    ],
)
async def test_youtube_errors_say_what_to_do(monkeypatch, error, says):
    def fail(query):
        raise RuntimeError(error)

    monkeypatch.setattr(api, "_extract", fail)
    with pytest.raises(LookupFailed, match=says):
        await YouTube().find("song")


async def test_stopping_while_a_song_loads_plays_nothing():
    youtube = SlowYouTube()
    voice = FakeVoice(None)
    player = Player(voice, youtube, changed, make_source=lambda url, v: url)
    loading = asyncio.create_task(player.add(song("a")))
    await settle()
    await player.stop(Notice.info("stopped"))
    youtube.release.set()
    await loading
    assert voice.source is None and player.current is None
    assert str(player.notice) == str(Notice.info("stopped"))  # not "Skipped a"


async def test_a_second_skip_of_the_same_song_leaves_the_next_one():
    voice = FakeVoice(None)
    youtube = SimpleNamespace(stream=lambda t: _ready(f"stream:{t.title}"))
    player = Player(voice, youtube, changed, make_source=lambda u, v: u)
    first = song("a")
    await player.add(first)
    await player.add(song("b"))
    await player.skip("me", first)
    await settle()
    assert player.current.title == "b"
    await player.skip("me", first)  # the same click, arriving late
    await settle()
    assert player.current.title == "b"
