"""core.cooldown: one shared wait per key."""

from butterbot.core.cooldown import Cooldown, wait_text


def test_a_key_waits_its_cooldown_and_others_dont():
    now = [100.0]
    cooldown = Cooldown(120, clock=lambda: now[0])
    assert cooldown.left("bob") == 0
    cooldown.start("bob")
    now[0] += 30
    assert cooldown.left("bob") == 90 and cooldown.left("amy") == 0
    now[0] += 90
    assert cooldown.left("bob") == 0
    cooldown.start("amy")  # bob's finished cooldown is dropped
    assert list(cooldown._last) == ["amy"]


def test_wait_text():
    assert wait_text(80) == "1m 20s" and wait_text(45) == "45s" and wait_text(0) == "1s"
