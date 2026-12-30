"""/play and /music: songs from YouTube (or SoundCloud when YouTube refuses) in
a voice channel, with a public player panel (decision 0014)."""

import asyncio
from dataclasses import replace

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import activity, embeds
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.logger import setup_logger
from butterbot.core.notice import Notice
from butterbot.core.replies import refuse
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.features.music import rules
from butterbot.features.music.api import LookupFailed, Songs
from butterbot.features.music.player import Player, ffmpeg_source, place
from butterbot.features.music.views import AddSongModal, Controls, MusicPanel

logger = setup_logger("Music")

TICK_SECONDS = 15  # how often a playing song's timer redraws


class Music(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.songs = Songs()
        self.players: dict[int, Player] = {}  # by server, while in a voice channel
        self.panels: dict[int, MusicPanel] = {}  # each server's newest panel
        self._idle: dict[int, asyncio.Task] = {}  # leaving after quiet minutes
        self.make_source = ffmpeg_source  # tests play silence instead
        self._starting: dict[int, asyncio.Lock] = {}  # by server: join only once

    async def cog_load(self) -> None:
        start_jobs(self.bot, self.tick)

    async def cog_unload(self) -> None:
        self.tick.cancel()
        for player in list(self.players.values()):
            await player.stop(Notice.info("⏹️ The music stopped for a bot update"))

    async def connect(self, channel: discord.VoiceChannel) -> discord.VoiceClient:
        return await channel.connect(self_deaf=True, timeout=20)

    # ---------------- Commands ----------------

    @app_commands.command(name="play", description="Play a song in your voice channel.")
    @app_commands.guild_only()
    @app_commands.describe(song="A song name (and artist), or a YouTube link")
    async def play(
        self,
        interaction: discord.Interaction,
        song: app_commands.Range[str, 1, 200],
    ) -> None:
        await self._queue(interaction, song, from_form=False)

    @app_commands.command(name="music", description="Show the music player.")
    @app_commands.guild_only()
    async def music(self, interaction: discord.Interaction) -> None:
        player = self.players.get(interaction.guild_id)
        if player is None:
            await refuse(interaction, "Nothing is playing. Start with `/play`.")
            return
        await self._post_panel(interaction, player)

    # ---------------- Queueing ----------------

    async def _queue(
        self, interaction: discord.Interaction, query: str, *, from_form: bool
    ) -> None:
        if refusal := rules.search_refusal(query):
            await refuse(interaction, refusal)
            return
        channel = getattr(getattr(interaction.user, "voice", None), "channel", None)
        if channel is None:
            await refuse(interaction, "Join a voice channel first, then try again.")
            return
        player = self.players.get(interaction.guild_id)
        if player is not None and player.voice.channel != channel:
            await refuse(
                interaction,
                f"The music is playing in {player.voice.channel.mention}. "
                "Join it to add songs.",
            )
            return
        if player is None and (refusal := _cant_join(channel)):
            await refuse(interaction, refusal)
            return

        # Finding the song takes a second or two: answer Discord first.
        await interaction.response.defer(ephemeral=from_form, thinking=True)
        try:
            found = await self.songs.find(query)
        except LookupFailed as e:
            await refuse(interaction, str(e))
            return
        user = interaction.user
        track = replace(found, by_id=user.id, by_name=user.display_name)
        async with self._starting.setdefault(interaction.guild_id, asyncio.Lock()):
            # Someone else's /play may have started the music meanwhile.
            player = self.players.get(interaction.guild_id)
            if player is not None and player.voice.channel != channel:
                await refuse(
                    interaction,
                    f"The music is playing in {player.voice.channel.mention}. "
                    "Join it to add songs.",
                )
                return
            queued = player.queue if player else []
            if refusal := rules.add_refusal(track, queued, user.id):
                await refuse(interaction, refusal)
                return
            if player is None:
                try:
                    player = await self._start(interaction.guild_id, channel)
                except (TimeoutError, discord.ClientException) as e:
                    logger.warning(f"Music: couldn't join {channel}: {e}")
                    await refuse(
                        interaction,
                        f"Couldn't join {channel.mention}. Check the bot can "
                        "**Connect** and **Speak** there, then try again.",
                    )
                    return

        title = f"**{track.title}** ({rules.clock(track.seconds)})"
        if track.source != "YouTube":
            title += f" from {track.source}"
        added = await player.add(track)
        if player.current is track:
            player.notice = Notice.info(f"▶️ {user.display_name} started {title}")
        elif place(player.queue, track):
            player.notice = Notice.info(
                f"➕ {user.display_name} added {title}: #{added} in the queue"
            )
        # else: YouTube gave no audio for it, and the panel already says so
        if from_form:
            await interaction.followup.send(
                embed=embeds.info(str(player.notice)), ephemeral=True
            )
            await self._changed(interaction.guild_id)
        else:
            await self._post_panel(interaction, player)

    async def _start(self, guild_id: int, channel) -> Player:
        voice = await self.connect(channel)
        player = Player(
            voice,
            self.songs,
            lambda: self._changed(guild_id),
            make_source=self.make_source,
        )
        self.players[guild_id] = player
        return player

    async def _post_panel(
        self, interaction: discord.Interaction, player: Player
    ) -> None:
        """Post the player as the newest message, removing the old panel: one
        panel per server, always the latest."""
        guild_id = interaction.guild_id
        panel = MusicPanel(player, self._controls(), player.voice.channel.mention)
        await panel.open(interaction)
        # Swapped only now: a /play posting at the same moment then finds this
        # panel (or its own) and removes it, so one panel stays live.
        old = self.panels.get(guild_id)
        # The interaction's own token stops working after 15 minutes: edit
        # through the channel instead, like the lottery panel.
        channel = interaction.channel
        if panel.message is not None and hasattr(channel, "get_partial_message"):
            panel.message = channel.get_partial_message(panel.message.id)
        self.panels[guild_id] = panel
        if old is not None:
            old.stop()
            try:
                await old.message.delete()
            except (discord.HTTPException, AttributeError):
                pass  # already deleted

    async def _changed(self, guild_id: int) -> None:
        """Something changed: redraw the panel, and start or cancel leaving."""
        player = self.players.get(guild_id)
        panel = self.panels.get(guild_id)
        if player is not None and player.stopped:
            self.players.pop(guild_id, None)
            self._cancel_idle(guild_id)
            if panel is not None:
                panel.stop()  # greys out on this last redraw
        elif player is not None:
            self._check_idle(guild_id)
        if panel is not None and (player is None or panel.player is player):
            await panel.update()

    # ---------------- Buttons ----------------

    def _controls(self) -> Controls:
        return Controls(
            pause=self._pause,
            skip=self._skip,
            stop=self._stop,
            quieter=lambda i: self._volume(i, rules.quieter),
            louder=lambda i: self._volume(i, rules.louder),
            add=self._ask_add,
        )

    async def _listener(self, interaction: discord.Interaction) -> Player | None:
        """The server's player, if this person is in its voice channel."""
        player = self.players.get(interaction.guild_id)
        if player is None:
            await refuse(
                interaction, "The music has stopped. Start again with `/play`."
            )
            return None
        voice = getattr(interaction.user, "voice", None)
        if getattr(voice, "channel", None) != player.voice.channel:
            await refuse(
                interaction,
                f"Join {player.voice.channel.mention} to control the music.",
            )
            return None
        return player

    async def _pause(self, interaction: discord.Interaction) -> None:
        if (player := await self._listener(interaction)) is None:
            return
        await interaction.response.defer()
        await player.toggle_pause(interaction.user.display_name)

    async def _skip(self, interaction: discord.Interaction) -> None:
        if (player := await self._listener(interaction)) is None:
            return
        track = player.current
        if track is None:
            await refuse(interaction, "Nothing is playing to skip.")
            return
        mod = is_owner_or_mod_check(interaction)
        if not rules.may_skip(track, interaction.user.id, mod):
            await refuse(
                interaction,
                f"Only <@{track.by_id}>, who queued it, or a mod can skip this song.",
            )
            return
        await interaction.response.defer()
        await player.skip(interaction.user.display_name, track)

    async def _stop(self, interaction: discord.Interaction) -> None:
        player = self.players.get(interaction.guild_id)
        if player is None:
            await refuse(interaction, "The music has already stopped.")
            return
        if not is_owner_or_mod_check(interaction):
            await refuse(
                interaction,
                "Only mods can stop the music. Skip your own songs instead.",
            )
            return
        await interaction.response.defer()
        name = interaction.user.display_name
        await player.stop(Notice.info(f"⏹️ {name} stopped the music"))

    async def _volume(self, interaction: discord.Interaction, change) -> None:
        if (player := await self._listener(interaction)) is None:
            return
        await interaction.response.defer()
        await player.set_volume(change(player.volume), interaction.user.display_name)

    async def _ask_add(self, interaction: discord.Interaction) -> None:
        if await self._listener(interaction) is None:
            return
        await interaction.response.send_modal(
            AddSongModal(lambda i, query: self._queue(i, query, from_form=True))
        )

    # ---------------- Leaving ----------------

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after) -> None:
        guild_id = member.guild.id
        player = self.players.get(guild_id)
        if player is None:
            return
        activity.start(
            activity.Activity(
                "Music: someone joined or left voice", where=str(member.guild)
            )
        )
        if member.id == self.bot.user.id and after.channel is None:
            # kicked or disconnected from the voice channel
            await player.stop(Notice.info("⏹️ The bot was disconnected from voice"))
            return
        self._check_idle(guild_id)

    def _check_idle(self, guild_id: int) -> None:
        """Leave after IDLE_SECONDS with nothing to play or nobody listening."""
        player = self.players.get(guild_id)
        if player is None or player.stopped:
            return
        idle = player.current is None and not player.queue
        if idle or not _listeners(player.voice.channel):
            if guild_id not in self._idle:
                self._idle[guild_id] = asyncio.create_task(self._leave_later(guild_id))
        else:
            self._cancel_idle(guild_id)

    def _cancel_idle(self, guild_id: int) -> None:
        task = self._idle.pop(guild_id, None)
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    async def _leave_later(self, guild_id: int) -> None:
        await asyncio.sleep(rules.IDLE_SECONDS)
        self._idle.pop(guild_id, None)
        player = self.players.get(guild_id)
        if player is not None:
            minutes = rules.IDLE_SECONDS // 60
            await player.stop(
                Notice.info(
                    f"👋 Left {player.voice.channel.mention} after {minutes} quiet minutes"
                )
            )

    # ---------------- Timer ----------------

    @tasks.loop(seconds=TICK_SECONDS)
    @keep_running
    async def tick(self) -> None:
        """Moves the song timer on each music player that's playing."""
        for guild_id, player in list(self.players.items()):
            panel = self.panels.get(guild_id)
            if (
                player.current
                and not player.paused
                and panel
                and panel.player is player
            ):
                await panel.update()

    @tick.before_loop
    async def _before_tick(self) -> None:
        await self.bot.wait_until_ready()


def _listeners(channel) -> list:
    """The people (not bots) in a voice channel."""
    return [m for m in getattr(channel, "members", []) if not m.bot]


def _cant_join(channel) -> str | None:
    me = channel.guild.me
    allowed = channel.permissions_for(me)
    if not (allowed.connect and allowed.speak):
        return (
            f"The bot can't join {channel.mention}: it needs **Connect** and **Speak** "
            "there."
        )
    if channel.user_limit and len(channel.members) >= channel.user_limit:
        return f"{channel.mention} is full."
    return None


async def setup(bot) -> None:
    await bot.add_cog(Music(bot))
