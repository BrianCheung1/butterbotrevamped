"""The player on its own: songs added while the next one loads, the timer,
and what YouTube's answers become."""

import asyncio
from types import SimpleNamespace

import discord
import pytest

from butterbot.core.notice import Notice
from butterbot.features.music import api
from butterbot.features.music.api import LookupFailed, Songs
from butterbot.features.music.player import Player, place
from butterbot.features.music.rules import Track
from butterbot.features.music.views import Controls, MusicPanel
from tests.music.conftest import FakeVoice, settle


def song(title: str) -> Track:
    return Track(title, f"https://youtu.be/{title}", 180, by_id=1)


class SlowSongs:
    """Each stream link waits until `release` is set."""

    def __init__(self) -> None:
        self.release = asyncio.Event()

    async def stream(self, track: Track) -> str:
        await self.release.wait()
        return f"stream:{track.title}"


async def changed() -> None:
    pass


async def test_a_song_added_while_the_next_loads_waits_its_turn():
    youtube = SlowSongs()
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
    no_page = {"title": "Odd", "id": "abc"}  # no page or length given
    answers = iter(
        [
            {"entries": [video]},
            video,
            {"entries": []},  # nothing on YouTube...
            {"entries": []},  # ...or SoundCloud
            {**video, "is_live": True},
            no_page,
        ]
    )
    monkeypatch.setattr(api, "_extract", lambda query, extra: next(answers))
    youtube = Songs()
    assert (await youtube.find("song")).seconds == 213
    found = await youtube.find("https://youtu.be/x")
    assert found.artist == "Rick" and found.page == "https://youtu.be/x"
    with pytest.raises(LookupFailed, match="Nothing on YouTube matches"):
        await youtube.find("zzz")
    assert (await youtube.find("a live one")).live
    odd = await youtube.find("odd")
    assert odd.page == "https://www.youtube.com/watch?v=abc" and not odd.live


@pytest.mark.parametrize(
    "error, says",
    [
        ("Sign in to confirm you're not a bot", "refusing the bot's links"),
        ("HTTP Error 429: Too Many Requests", "refusing the bot's links"),
        ("Private video", "private or unavailable"),
        ("Sign in to confirm your age", "age-restricted"),
        ("something odd", "Couldn't get that song"),
    ],
)
async def test_youtube_errors_say_what_to_do(monkeypatch, error, says):
    def fail(query, extra):
        raise RuntimeError(error)

    monkeypatch.setattr(api, "_extract", fail)
    with pytest.raises(LookupFailed, match=says):
        await Songs().find("https://youtu.be/x")  # a link: no SoundCloud try


async def test_stopping_while_a_song_loads_plays_nothing():
    youtube = SlowSongs()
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


def test_the_same_song_twice_has_two_places():
    a, again = song("a"), song("a")
    assert a == again  # equal by value...
    assert place([a, again], again) == 2  # ...but each has its own place
    assert place([a], again) == 0


async def test_the_loading_panel_has_no_empty_text():
    youtube = SlowSongs()
    player = Player(FakeVoice(None), youtube, changed, make_source=lambda u, v: u)
    loading = asyncio.create_task(player.add(song("a")))
    await settle()
    await player.add(song("b"))
    player.queue.append(song("c"))
    panel = MusicPanel(player, Controls(*[changed] * 6), "#vc")
    panel.draw()
    texts = [i for i in panel.walk_children() if isinstance(i, discord.ui.TextDisplay)]
    assert texts and all(t.content.strip() for t in texts)
    youtube.release.set()
    await loading


def test_cookies_are_used_only_when_the_file_is_there(monkeypatch, tmp_path):
    monkeypatch.delenv("YOUTUBE_COOKIES", raising=False)
    assert "cookiefile" not in api.options()
    monkeypatch.setenv("YOUTUBE_COOKIES", str(tmp_path / "missing.txt"))
    assert "cookiefile" not in api.options()  # a wrong path doesn't break lookups
    cookies = tmp_path / "youtube_cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setenv("YOUTUBE_COOKIES", str(cookies))
    assert api.options()["cookiefile"] == str(cookies)


def soundcloud(answers: dict):
    """An _extract where YouTube refuses the bot and SoundCloud answers from
    `answers` (by URL; a missing one is locked)."""

    def extract(query, extra):
        if query.startswith("scsearch"):
            # yt-dlp lists only `playlistend` results: all of them must be asked for
            shown = {**api.OPTIONS, **extra}["playlistend"]
            return {"entries": [{"url": url} for url in list(answers)[:shown]]}
        if answers.get(query):
            return answers[query]
        if "soundcloud" in query:
            raise RuntimeError("This video is DRM protected")
        raise RuntimeError("Sign in to confirm you're not a bot")

    return extract


async def test_a_search_youtube_refuses_plays_from_soundcloud(monkeypatch):
    track = {"title": "Sandstorm", "duration": 227.1, "uploader": "Darude",
             "format_id": "hls_aac_160k"}  # fmt: skip
    monkeypatch.setattr(
        api,
        "_extract",
        soundcloud({
            "https://soundcloud.com/locked": None,  # DRM: raises below
            "https://soundcloud.com/preview": {**track, "format_id": "http_mp3_preview"},
            "https://soundcloud.com/mix": {**track, "duration": 7200},
            "https://soundcloud.com/darude/sandstorm": track,
        }),
    )  # fmt: skip
    found = await Songs().find("darude sandstorm")
    assert found.source == "SoundCloud" and found.seconds == 227
    assert found.page == "https://soundcloud.com/darude/sandstorm"
    assert found.artist == "Darude"


async def test_nothing_playable_anywhere_says_so(monkeypatch):
    monkeypatch.setattr(api, "_extract", soundcloud({}))
    with pytest.raises(LookupFailed, match="SoundCloud has nothing playable") as e:
        await Songs().find("shake it off")
    assert e.value.blocked
