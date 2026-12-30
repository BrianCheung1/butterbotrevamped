"""Music limits, who may skip, and how times look."""

from butterbot.features.music import rules
from butterbot.features.music.rules import Track


def song(by: int = 1, seconds: int = 180) -> Track:
    return Track("Song", "https://youtu.be/x", seconds, by_id=by)


def test_clock_and_bar():
    assert rules.clock(65) == "1:05"
    assert rules.clock(3723) == "1:02:03"
    assert rules.clock(-4) == "0:00"
    assert rules.bar(0, 200, width=4) == "`0:00` ●─── `3:20`"
    assert rules.bar(100, 200, width=4) == "`1:40` ━━●─ `3:20`"
    assert rules.bar(999, 200, width=4) == "`16:39` ━━━● `3:20`"  # never past the end


def test_what_can_be_searched():
    assert rules.search_refusal("blinding lights") is None
    assert rules.search_refusal("https://youtu.be/dQw4w9WgXcQ") is None
    assert rules.search_refusal("https://music.youtube.com/watch?v=x") is None
    assert "Spotify" in rules.search_refusal("https://open.spotify.com/track/abc")
    assert rules.search_refusal("https://soundcloud.com/a/b") is None
    assert "Only SoundCloud and YouTube" in rules.search_refusal("https://x.com/a")
    assert rules.search_refusal("  ")


def test_queue_limits():
    assert rules.add_refusal(song(), [], 1) is None
    live = Track("Radio", "https://youtu.be/r", 0, live=True)
    assert "Live streams" in rules.add_refusal(live, [], 1)
    assert "how long" in rules.add_refusal(song(seconds=0), [], 1)
    assert "up to 15:00" in rules.add_refusal(
        song(seconds=rules.MAX_SECONDS + 1), [], 1
    )
    mine = [song(by=1)] * rules.PER_PERSON
    assert "10 songs waiting" in rules.add_refusal(song(by=1), mine, 1)
    assert rules.add_refusal(song(by=2), mine, 2) is None  # someone else still can
    full = [song(by=n) for n in range(rules.QUEUE_LIMIT)]
    assert "queue is full" in rules.add_refusal(song(by=99), full, 99)


def test_who_may_skip_and_volume_steps():
    assert rules.may_skip(song(by=1), 1, is_mod=False)
    assert not rules.may_skip(song(by=1), 2, is_mod=False)
    assert rules.may_skip(song(by=1), 2, is_mod=True)
    assert (
        rules.louder(145) == rules.VOLUME_MAX and rules.quieter(5) == rules.VOLUME_MIN
    )
