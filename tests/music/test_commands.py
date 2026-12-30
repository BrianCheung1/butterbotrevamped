"""/play, the player panel's buttons, the queue moving on, and leaving."""

from types import SimpleNamespace

import discord

from butterbot.core.replies import NO_PINGS
from butterbot.features.music import cog as music_cog
from butterbot.features.music import rules
from butterbot.features.music.views import AddSongModal, MusicPanel, SongPicker
from tests.fakes import fill, layout_text, pick, press
from tests.music.conftest import MOD, click, member, settle


async def play(cog, server, user, song: str, choice: int = 0):
    """/play `song`, then pick result `choice` from the private list (a link
    is queued without one). The pick's click is `i.picked`."""
    i = click(server, user)
    await cog.play.callback(cog, i, song)
    await settle()
    i.picked = None
    if (picker := shown_picker(i)) is not None:
        i.picked = click(server, user)
        await pick(picker, str(choice), i.picked)
        await settle()
    return i


def shown_picker(i) -> SongPicker | None:
    views = [f.get("view") for f in i.followups]
    return next((v for v in views if isinstance(v, SongPicker)), None)


def posted(server):
    """The last panel posted in the text channel (after a pick)."""
    return server.text.sent[-1]["view"]


def refusal(i) -> str:
    [sent] = i.sent or i.followups
    assert sent.get("ephemeral")
    return sent["embed"].description


def panel(cog, server) -> MusicPanel:
    return cog.panels[server.guild.id]


async def test_play_joins_your_channel_and_posts_the_player(cog, server):
    i = await play(cog, server, member(server, 1), "first song")
    player = cog.players[server.guild.id]
    assert cog.connected.channel is server.voice
    assert player.current.title == "first song" and player.current.by_id == 1
    assert cog.connected.source.url == "stream:first song"
    [picker] = i.followups  # the private list replaces the "thinking..." message
    assert picker["ephemeral"] and isinstance(picker["view"], SongPicker)
    text = layout_text(posted(server))  # the panel goes in the channel
    assert "Now playing" in text and "**first song**" in text
    assert "Queued by <@1>" in text and "▶️ User1 started" in text
    assert "Nothing queued" in text and "🔊 50%" in text


async def test_a_second_song_queues_and_the_panel_moves_down(cog, server):
    await play(cog, server, member(server, 1), "first song")
    old = panel(cog, server)
    await play(cog, server, member(server, 2), "second song")
    new = panel(cog, server)
    assert new is not old and old.is_finished()
    text = layout_text(new)
    assert "➕ User2 added **second song** (3:00): #1 in the queue" in text
    assert "`1.` second song (3:00) • <@2>" in text

    cog.connected.finish()  # the first song ends: the second plays
    await settle()
    assert cog.players[server.guild.id].current.title == "second song"
    edit = new.message.edits[-1]
    assert "**second song**" in layout_text(edit["view"])
    assert edit["allowed_mentions"] is NO_PINGS  # never pings who queued it


async def test_refused_before_anything_plays(cog, server):
    outsider = member(server, 3, in_voice=False)
    i = click(server, outsider)
    await cog.play.callback(cog, i, "song")
    assert "Join a voice channel first" in refusal(i)

    for song, why in [
        ("https://open.spotify.com/track/x", "Spotify links"),
        ("https://bandcamp.com/x", "Only SoundCloud and YouTube links"),
        ("nothing", "Nothing playable matches"),
    ]:
        i = await play(cog, server, member(server, 1), song)
        assert i.picked is None and why in refusal(i), song
    for song, why in [("long", "songs can be up to 15:00"), ("live", "Live streams")]:
        i = await play(cog, server, member(server, 1), song)
        assert why in refusal(i.picked), song  # refused when picked
    assert cog.players == {}  # nothing joined voice for a refused song


async def test_only_whoever_queued_it_or_a_mod_can_skip(cog, server):
    owner, other = member(server, 1), member(server, 2)
    await play(cog, server, owner, "first")
    await play(cog, server, owner, "second")
    view = panel(cog, server)

    i = click(server, other)
    await press(view, "⏭️ Skip", i)
    assert "Only <@1>, who queued it, or a mod" in refusal(i)

    await press(view, "⏭️ Skip", click(server, owner))
    await settle()
    player = cog.players[server.guild.id]
    assert player.current.title == "second"
    assert "⏭️ User1 skipped **first**" in layout_text(view)

    await press(view, "⏭️ Skip", click(server, member(server, MOD)))  # a mod
    await settle()
    assert player.current is None  # nothing left: it waits, then leaves


async def test_pause_and_volume_from_the_panel(cog, server):
    user = member(server, 1)
    await play(cog, server, user, "song")
    view, player = panel(cog, server), cog.players[server.guild.id]

    await press(view, "⏸️ Pause", click(server, user))
    assert cog.connected.is_paused() and "⏸️ Paused" in layout_text(view)
    await press(view, "▶️ Resume", click(server, user))
    assert cog.connected.is_playing()

    await press(view, "🔊", click(server, user))
    assert player.volume == 60 and cog.connected.source.volume == 0.6
    player.volume = rules.VOLUME_MAX
    view.redraw()
    louder = next(b for b in view.walk_children() if getattr(b, "label", "") == "🔊")
    assert louder.disabled


async def test_someone_outside_the_channel_cant_press(cog, server):
    await play(cog, server, member(server, 1), "song")
    i = click(server, member(server, 4, in_voice=False))
    await press(panel(cog, server), "⏸️ Pause", i)
    assert "Join <#50> to control the music" in refusal(i)


async def test_only_mods_stop_and_it_leaves_voice(cog, server):
    user = member(server, 1)
    await play(cog, server, user, "song")
    view = panel(cog, server)

    i = click(server, user)
    await press(view, "⏹️ Stop", i)
    assert "Only mods can stop" in refusal(i)

    await press(view, "⏹️ Stop", click(server, member(server, MOD)))
    assert cog.connected.disconnected and cog.players == {}
    assert view.is_finished()
    assert "Music stopped" in layout_text(
        view
    ) and "User9 stopped the music" in layout_text(view)


async def test_a_song_youtube_wont_give_is_skipped(cog, server):
    cog.songs.broken.add("broken")
    user = member(server, 1)
    await play(cog, server, user, "first")
    await play(cog, server, user, "broken")
    await play(cog, server, user, "third")
    cog.connected.finish()
    await settle()
    player = cog.players[server.guild.id]
    assert player.current.title == "third"
    assert "Skipped **broken**" in layout_text(panel(cog, server))


async def test_add_song_form_queues_privately(cog, server):
    user = member(server, 1)
    await play(cog, server, user, "first")
    i = click(server, user)
    await press(panel(cog, server), "➕ Add song", i)
    [form] = i.modals
    assert isinstance(form, AddSongModal)
    submit = click(server, user)
    fill(form, "query", "from the form")
    await form.on_submit(submit)
    await settle()
    [reply] = submit.followups
    assert reply["ephemeral"] and isinstance(reply["view"], SongPicker)
    choose = click(server, user)
    await pick(reply["view"], "2", choose)
    await settle()
    text = layout_text(reply["view"])
    assert "added **from the form (remix)**" in text  # the picker says what it did
    assert "from the form (remix)" in layout_text(panel(cog, server))
    assert len(server.text.sent) == 1  # the same panel, not a new one


async def test_leaves_after_quiet_minutes(cog, server, monkeypatch):
    monkeypatch.setattr(rules, "IDLE_SECONDS", 0)
    await play(cog, server, member(server, 1), "song")
    cog.connected.finish()  # the only song ends
    await settle()
    assert cog.connected.disconnected and cog.players == {}
    assert "after 0 quiet minutes" in layout_text(panel(cog, server))


async def test_everyone_leaving_the_channel_starts_the_clock(cog, server, monkeypatch):
    user = member(server, 1)
    await play(cog, server, user, "song")
    monkeypatch.setattr(rules, "IDLE_SECONDS", 0)
    server.voice.members.clear()  # they left
    user.guild = server.guild
    await cog.on_voice_state_update(user, None, None)
    await settle()
    assert cog.players == {}


async def test_disconnected_by_someone_stops_the_player(cog, server):
    await play(cog, server, member(server, 1), "song")
    bot_member = cog.bot.user
    bot_member.guild = server.guild
    after = type("State", (), {"channel": None})()
    await cog.on_voice_state_update(bot_member, None, after)
    assert cog.players == {}
    assert "disconnected from voice" in layout_text(panel(cog, server))


async def test_music_reposts_the_player_or_says_nothing_is_on(cog, server):
    i = click(server, member(server, 1))
    await cog.music.callback(cog, i)
    assert "Nothing is playing" in refusal(i)

    await play(cog, server, member(server, 1), "song")
    old = panel(cog, server)
    i = click(server, member(server, 1))
    await cog.music.callback(cog, i)
    assert panel(cog, server) is not old and old.is_finished()


async def test_the_timer_redraws_a_playing_song(cog, server):
    await play(cog, server, member(server, 1), "song")
    view = panel(cog, server)
    before = len(view.message.edits)
    await cog.tick.coro(cog)
    assert len(view.message.edits) == before + 1
    assert music_cog.TICK_SECONDS == 15


async def test_a_song_from_soundcloud_says_so(cog, server):
    await play(cog, server, member(server, 1), "soundcloud sandstorm")
    view = posted(server)
    text = layout_text(view)
    assert "started **soundcloud sandstorm** (3:00) from SoundCloud" in text
    assert "Uploader • from SoundCloud" in text
    links = [b for b in view.walk_children() if getattr(b, "url", None)]
    assert [(b.label, b.url) for b in links] == [
        ("SoundCloud", "https://soundcloud.com/a/b")
    ]


async def test_buttons_keep_their_ids_over_redraws(cog, server):
    """A click on the copy of the panel still on someone's screen must reach
    the redrawn one (the timer redraws it every few seconds)."""
    await play(cog, server, member(server, 1), "first song")
    shown = panel(cog, server)

    def ids():
        return sorted(
            b.custom_id for b in shown.walk_children() if getattr(b, "custom_id", None)
        )

    before = ids()
    shown.redraw()
    assert ids() == before and "music:pause" in before


async def test_the_picker_lists_exact_names_and_queues_each_pick(cog, server):
    user = member(server, 1)
    i = await play(cog, server, user, "story")
    picker = shown_picker(i)
    text = layout_text(picker)
    assert "`1.` **story**" in text and "`3.` **story (remix)**" in text
    assert "Artist • 3:00" in text and "from YouTube" in text
    [menu] = [m for m in picker.walk_children() if hasattr(m, "options")]
    assert [o.label for o in menu.options] == [
        "1. story", "2. story (live)", "3. story (remix)"
    ]  # fmt: skip
    again = click(server, user)
    await pick(picker, "1", again)  # a second pick from the same list
    await settle()
    player = cog.players[server.guild.id]
    assert player.current.title == "story"
    assert [t.title for t in player.queue] == ["story (live)"]
    assert "#1 in the queue" in layout_text(picker)


async def test_a_pick_after_leaving_voice_is_refused(cog, server):
    user = member(server, 1)
    i = click(server, user)
    await cog.play.callback(cog, i, "song")
    user.voice = None  # left before picking
    late = click(server, user)
    await pick(shown_picker(i), "0", late)
    assert "Join a voice channel first" in refusal(late)
    assert cog.players == {}


async def test_a_link_is_queued_without_a_list(cog, server):
    i = await play(cog, server, member(server, 1), "https://youtu.be/abc")
    assert i.picked is None
    [sent] = i.followups  # the public panel replaces "thinking..."
    assert not sent.get("ephemeral")
    assert "**https://youtu.be/abc**" in layout_text(sent["view"])


async def test_a_pick_in_a_channel_the_bot_cant_post_in_still_plays(cog, server):
    server.text.fail = discord.Forbidden(SimpleNamespace(status=403, reason=""), "")
    i = await play(cog, server, member(server, 1), "song")
    assert cog.players[server.guild.id].current.title == "song"
    assert "started **song**" in layout_text(shown_picker(i))  # told in the list
