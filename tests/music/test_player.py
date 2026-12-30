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


class FakeExtract:
    """yt-dlp as the bot uses it: searches list `listed` (as many as asked
    for), and each link answers from `details`; a link missing there is
    locked (SoundCloud) or refused (YouTube)."""

    def __init__(self, listed: dict[str, list[dict]], details: dict[str, dict]):
        self.listed, self.details, self.asked = listed, details, []

    def __call__(self, query: str, extra: dict) -> dict:
        self.asked.append(query)
        options = {**api.OPTIONS, **extra}
        if ":" in query and query.split(":")[0] in ("scsearch8", "ytsearch5"):
            site = "soundcloud" if query.startswith("sc") else "youtube"
            entries = self.listed.get(site, [])[: options["playlistend"]]
            return {"entries": entries}
        if query in self.details:
            return self.details[query]
        if "soundcloud" in query:
            raise RuntimeError("This video is DRM protected")
        raise RuntimeError("Sign in to confirm you're not a bot")


SANDSTORM = {
    "title": "Sandstorm (Radio Edit)", "duration": 227.1, "uploader": "Darude",
    "format_id": "hls_aac_160k", "thumbnail": "https://i1.sndcdn.com/x.jpg",
}  # fmt: skip


async def test_a_search_lists_soundcloud_songs_that_play_in_full(monkeypatch):
    links = [f"https://soundcloud.com/x/{n}" for n in range(8)]
    fake = FakeExtract(
        {"soundcloud": [{"url": u} for u in links]},
        {
            # links[0] is locked (DRM): not in details
            links[1]: {**SANDSTORM, "format_id": "http_mp3_preview"},  # 30 s preview
            links[2]: {**SANDSTORM, "duration": 7200},  # a 2-hour mix
            **{u: {**SANDSTORM, "title": f"Sandstorm {n}"} for n, u in enumerate(links) if n >= 3},
        },
    )  # fmt: skip
    monkeypatch.setattr(api, "_extract", fake)
    found = await Songs().search("darude sandstorm")
    assert [t.title for t in found] == [f"Sandstorm {n}" for n in range(3, 8)]
    assert all(t.source == "SoundCloud" and t.artist == "Darude" for t in found)
    assert found[0].page == links[3] and found[0].seconds == 227
    assert not any(q.startswith("ytsearch") for q in fake.asked)  # SoundCloud had some


async def test_youtube_is_listed_when_soundcloud_has_nothing_playable(monkeypatch):
    video = {"id": "abc", "title": "Song (Official Video)", "channel": "Band",
             "duration": 200, "thumbnails": [{"url": "small"}, {"url": "big"}]}  # fmt: skip
    fake = FakeExtract(
        {
            "soundcloud": [{"url": "https://soundcloud.com/locked"}],
            "youtube": [
                video,
                {**video, "id": "live", "live_status": "is_live"},
                {**video, "id": "long", "duration": 3600},
            ],
        },
        {},
    )
    monkeypatch.setattr(api, "_extract", fake)
    [found] = await Songs().search("song")
    assert found.title == "Song (Official Video)" and found.source == "YouTube"
    assert found.page == "https://www.youtube.com/watch?v=abc"
    assert found.thumbnail == "big" and found.artist == "Band"


async def test_nothing_playable_anywhere_says_so(monkeypatch):
    monkeypatch.setattr(api, "_extract", FakeExtract({}, {}))
    with pytest.raises(LookupFailed, match="Nothing playable matches"):
        await Songs().search("zzz")


async def test_links_are_looked_up_as_they_are(monkeypatch):
    video = {"id": "x", "title": "Song", "webpage_url": "https://youtu.be/x",
             "duration": 213, "uploader": "Rick"}  # fmt: skip
    fake = FakeExtract(
        {},
        {
            "https://soundcloud.com/darude/sandstorm": SANDSTORM,
            "https://soundcloud.com/a/preview": {**SANDSTORM, "format_id": "preview"},
            "https://youtu.be/x": video,
            "https://youtube.com/playlist?list=p": {"entries": [video]},
        },
    )
    monkeypatch.setattr(api, "_extract", fake)
    songs = Songs()
    track = await songs.link("https://soundcloud.com/darude/sandstorm")
    assert track.source == "SoundCloud" and track.title == "Sandstorm (Radio Edit)"
    with pytest.raises(LookupFailed, match="30-second preview"):
        await songs.link("https://soundcloud.com/a/preview")
    track = await songs.link("https://youtu.be/x")
    assert track.source == "YouTube" and track.artist == "Rick"
    first = await songs.link("https://youtube.com/playlist?list=p")
    assert first.title == "Song"  # a playlist plays its first video
    with pytest.raises(LookupFailed, match="refusing the bot"):
        await songs.link("https://youtu.be/blocked")


@pytest.mark.parametrize(
    "error, says",
    [
        ("Sign in to confirm you're not a bot", "refusing the bot"),
        ("HTTP Error 429: Too Many Requests", "refusing the bot"),
        ("Private video", "private or unavailable"),
        ("Sign in to confirm your age", "age-restricted"),
        ("This video is DRM protected", "locked on YouTube"),
        ("something odd", "Couldn't get that song"),
    ],
)
async def test_lookup_errors_say_what_to_do(monkeypatch, error, says):
    def fail(query, extra):
        raise RuntimeError(error)

    monkeypatch.setattr(api, "_extract", fail)
    with pytest.raises(LookupFailed, match=says):
        await Songs().link("https://youtu.be/x")
