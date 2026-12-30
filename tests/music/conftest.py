"""Stand-ins for a voice connection and YouTube, and a server to play in."""

import asyncio
from types import SimpleNamespace

import discord
import pytest

from butterbot.features.music.api import LookupFailed
from butterbot.features.music.cog import Music
from butterbot.features.music.rules import Track
from tests.fakes import FakeBot, FakeChannel, FakeInteraction, FakeUser

MOD = 9


class FakeVoice:
    """A voice connection: plays one source at a time, calls `after` when it
    ends or is stopped (discord.py does that from its player thread)."""

    def __init__(self, channel) -> None:
        self.channel = channel
        self.source = None
        self.after = None
        self._paused = False
        self.disconnected = False

    def play(self, source, *, after) -> None:
        if self.source is not None:
            raise discord.ClientException("Already playing audio.")
        self.source, self.after = source, after

    def is_playing(self) -> bool:
        return self.source is not None and not self._paused

    def is_paused(self) -> bool:
        return self.source is not None and self._paused

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def stop(self) -> None:
        if self.source is not None:
            self.finish()

    def finish(self) -> None:
        """The song ended."""
        self.source, self._paused = None, False
        self.after(None)

    async def disconnect(self, force: bool = False) -> None:
        self.disconnected = True


class FakeSongs:
    """A search finds three songs, the first named after it: from YouTube, or
    SoundCloud when it starts with "soundcloud ". `long`, `live` and `broken`
    titles test the limits and a song that won't play; `nothing` finds none.
    A link finds one YouTube video named after it."""

    def __init__(self) -> None:
        self.broken: set[str] = set()

    async def search(self, query: str) -> list[Track]:
        if query == "nothing":
            raise LookupFailed("Nothing playable matches **nothing**.")
        if query.startswith("soundcloud "):
            return [
                Track(
                    query, "https://soundcloud.com/a/b", 180, artist="Uploader",
                    source="SoundCloud",
                )
            ]  # fmt: skip
        seconds = {"long": 20 * 60, "live": 0}.get(query, 180)
        return [
            Track(
                title, f"https://youtu.be/{title}", seconds, artist="Artist",
                live=query == "live",
            )
            for title in (query, f"{query} (live)", f"{query} (remix)")
        ]  # fmt: skip

    async def link(self, url: str) -> Track:
        return Track(url, url, 200, artist="Channel")

    async def stream(self, track: Track) -> str:
        if track.title in self.broken:
            raise LookupFailed("YouTube gave no audio for it.")
        return f"stream:{track.title}"


async def settle() -> None:
    """Let the next song start (discord.py's `after` hops onto the loop)."""
    for _ in range(10):
        await asyncio.sleep(0)


@pytest.fixture
def server():
    guild = SimpleNamespace(id=1, me=FakeUser(999, "Butterbot"))
    allowed = SimpleNamespace(connect=True, speak=True)
    voice = SimpleNamespace(
        id=50, mention="<#50>", members=[], guild=guild, user_limit=0,
        permissions_for=lambda member: allowed,
    )  # fmt: skip
    text = FakeChannel(5)
    text.guild = guild
    return SimpleNamespace(guild=guild, voice=voice, text=text)


@pytest.fixture
def cog(db, server):
    bot = FakeBot(db)
    bot.user = server.guild.me
    music = Music(bot)
    music.songs = FakeSongs()

    async def connect(channel):
        music.connected = FakeVoice(channel)
        return music.connected

    music.connect = connect
    music.make_source = lambda url, volume: SimpleNamespace(
        url=url, volume=volume / 100
    )
    return music


def member(server, user_id: int, *, in_voice: bool = True) -> FakeUser:
    user = FakeUser(user_id, f"User{user_id}")
    user.voice = SimpleNamespace(channel=server.voice) if in_voice else None
    if in_voice and user not in server.voice.members:
        server.voice.members.append(user)
    return user


def click(server, user) -> FakeInteraction:
    i = FakeInteraction(user, server.text)
    i.guild_id = server.guild.id
    mods = {MOD}
    i.client = SimpleNamespace(owner_ids=set())
    i.guild = SimpleNamespace(
        id=server.guild.id,
        get_member=lambda uid: SimpleNamespace(
            guild_permissions=SimpleNamespace(moderate_members=uid in mods)
        ),
    )
    return i
