"""The music player panel, the song picker and the Add song form."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta

import discord

from butterbot.core import layout
from butterbot.core.clock import utcnow
from butterbot.core.embeds import Color, clip, plural, relative
from butterbot.core.notice import Notice
from butterbot.core.views import UNTIL_RESTART
from butterbot.features.music import rules
from butterbot.features.music.player import Player

Click = Callable[[discord.Interaction], Awaitable[None]]
FORM_TIMEOUT = 600  # a closed form never answers: let discord.py forget it


@dataclass(frozen=True)
class Controls:
    """What each button does: the cog's handlers."""

    pause: Click
    skip: Click
    stop: Click
    quieter: Click
    louder: Click
    add: Click


class MusicPanel(layout.OwnedLayout):
    """The server's player: the song playing and its timer, who queued it, the
    volume and what's up next. Anyone can press it; the cog checks who may do
    what (in the voice channel, whoever queued it, mods). Public with no timer:
    it greys out when the music stops or the bot restarts. One per server,
    so it's left out of PANEL_LIMIT: opening stats screens can't grey out a
    paused player while the bot is still in voice."""

    limited = False

    def __init__(self, player: Player, controls: Controls, where: str) -> None:
        super().__init__(None, timeout=UNTIL_RESTART)
        self.player = player
        self.controls = controls
        self.where = where  # the voice channel's mention

    def draw(self) -> None:
        player, items = self.player, []
        if player.notice:
            items.append(layout.small(str(player.notice)))
        track = player.current
        if player.stopped:
            items += [layout.heading("⏹️ Music stopped"), layout.text(STOPPED)]
        elif track is None:
            loading = bool(player.queue)
            if loading:  # Discord refuses an empty text, so no line under it
                items.append(layout.heading("🎵 Loading the next song…"))
            else:
                items += [layout.heading("🎵 Nothing playing"), layout.text(IDLE)]
        else:
            items.append(layout.heading("🎵 Now playing"))
            items.append(layout.top(now_playing(player), track.thumbnail, track.title))
        items += [layout.divider(), layout.text(up_next(player.queue))]
        items.append(
            layout.small(
                f"In {self.where} • {rules.QUEUE_LIMIT} songs max, "
                f"{rules.PER_PERSON} each, up to {rules.clock(rules.MAX_SECONDS)} long"
            )
        )
        color = Color.NEUTRAL if player.stopped or track is None else Color.INFO
        self.add_item(layout.card(*items, color=color))
        self.add_item(self._controls(track))
        self.add_item(self._more())

    def _controls(self, track) -> discord.ui.ActionRow:
        live = not self.player.stopped
        playing = live and track is not None
        c = self.controls
        pause = "▶️ Resume" if self.player.paused else "⏸️ Pause"
        # Fixed ids: the timer redraws the panel every few seconds, and a click
        # on the copy still on someone's screen must reach the new buttons.
        buttons = [
            layout.button(pause, c.pause if playing else None, custom_id="music:pause"),
            layout.button("⏭️ Skip", c.skip if playing else None, custom_id="music:skip"),
            layout.button("⏹️ Stop", c.stop if live else None, style=discord.ButtonStyle.danger, custom_id="music:stop"),
            layout.button("🔉", c.quieter if live and self.player.volume > rules.VOLUME_MIN else None, custom_id="music:quieter"),
            layout.button("🔊", c.louder if live and self.player.volume < rules.VOLUME_MAX else None, custom_id="music:louder"),
        ]  # fmt: skip
        return layout.row(*buttons)

    def _more(self) -> discord.ui.ActionRow:
        """Add song, and a link to the song playing (YouTube or SoundCloud)."""
        live = not self.player.stopped
        add = self.controls.add if live else None
        items = [layout.button("➕ Add song", add, custom_id="music:add")]
        current = self.player.current
        if live and current is not None and current.page.startswith("http"):
            items.append(layout.button(current.source, url=current.page))
        return layout.row(*items)


STOPPED = "Queue a song with `/play` to start again."
IDLE = (
    "Add a song with **➕ Add song** or `/play`. The bot leaves after 3 quiet minutes."
)


def now_playing(player: Player) -> str:
    track = player.current
    lines = [f"**{clip(track.title, 120)}**"]
    by = [clip(track.artist, 80)] if track.artist else []
    if track.source != "YouTube":  # YouTube refused the search: say what played
        by.append(f"from {track.source}")
    if by:
        lines.append(" • ".join(by))
    lines.append(rules.bar(player.elapsed(), track.seconds))
    if player.paused:
        timer = "⏸️ Paused"
    else:
        timer = f"Ends {relative(utcnow() + timedelta(seconds=player.left()))}"
    lines.append(f"{timer} • 🔊 {player.volume}%")
    lines.append(f"-# Queued by <@{track.by_id}>")
    return "\n".join(lines)


def up_next(queue: list[rules.Track]) -> str:
    if not queue:
        return "**Up next**\nNothing queued."
    shown = queue[: rules.UP_NEXT_SHOWN]
    lines = [
        f"`{i}.` {clip(t.title, 60)} ({rules.clock(t.seconds)}) • <@{t.by_id}>"
        for i, t in enumerate(shown, 1)
    ]
    if len(queue) > len(shown):
        lines.append(f"-# …and {plural(len(queue) - len(shown), 'more song')}")
    total = sum(t.seconds for t in queue)
    return f"**Up next ({len(queue)} • {rules.clock(total)})**\n" + "\n".join(lines)


PICK_TIMEOUT = 600  # seconds: a private message can be edited for 15 minutes
Pick = Callable[[discord.Interaction, rules.Track], Awaitable[Notice | None]]


class SongPicker(layout.OwnedLayout):
    """A search's results, for the person who searched: each pick queues
    that exact song, and more can be picked. Private; their next search
    replaces it."""

    private_kind = "music-picker"

    def __init__(
        self, owner_id: int, query: str, tracks: list[rules.Track], pick: Pick
    ) -> None:
        super().__init__(owner_id, timeout=PICK_TIMEOUT)
        self.query, self.tracks, self.pick = query, tracks, pick
        self.notice: Notice | None = None  # what the last pick did

    def draw(self) -> None:
        source = self.tracks[0].source
        items = [layout.heading(f"🔎 {clip(self.query, 80)}")]
        if self.notice:
            items.append(layout.small(str(self.notice)))
        items.append(layout.text(picker_lines(self.tracks)))
        items.append(layout.small(picker_footer(source)))
        menu = discord.ui.Select(
            placeholder="Pick a song to queue",
            options=[
                discord.SelectOption(
                    label=clip(f"{i}. {t.title}", 100),
                    value=str(i - 1),
                    description=clip(_by(t), 100),
                )
                for i, t in enumerate(self.tracks, 1)
            ],
        )
        menu.callback = self._picked
        items.append(layout.row(menu))
        self.add_item(layout.card(*items))

    async def _picked(self, interaction: discord.Interaction) -> None:
        track = self.tracks[int(interaction.data["values"][0])]
        notice = await self.pick(interaction, track)
        if notice is not None:
            self.notice = notice
            await self.show(interaction)


def picker_lines(tracks: list[rules.Track]) -> str:
    return "\n".join(
        f"`{i}.` **{clip(t.title, 90)}**\n-# {_by(t)}" for i, t in enumerate(tracks, 1)
    )


def picker_footer(source: str) -> str:
    if source == "SoundCloud":
        return "From SoundCloud • pick one to queue it"
    return (
        "SoundCloud has nothing playable, so these are from YouTube. YouTube "
        "often refuses the bot, so one may not play."
    )


def _by(track: rules.Track) -> str:
    parts = [track.artist] if track.artist else []
    return " • ".join([*parts, rules.clock(track.seconds)])


class AddSongModal(discord.ui.Modal):
    """The panel's Add song: what /play takes."""

    def __init__(self, add: Callable[[discord.Interaction, str], Awaitable[None]]):
        super().__init__(title="Add a song", timeout=FORM_TIMEOUT)
        self.add = add
        self.query = discord.ui.TextInput(
            placeholder="darude sandstorm", min_length=1, max_length=200
        )
        self.add_item(
            discord.ui.Label(
                text="Song name, or a SoundCloud or YouTube link",
                description="A name shows SoundCloud's results to pick from; a "
                "link is queued after the songs waiting",
                component=self.query,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.add(interaction, self.query.value.strip())
