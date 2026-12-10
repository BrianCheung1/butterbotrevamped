from datetime import timedelta

from butterbot.features.moderation import rules


def test_mute_length():
    assert rules.mute_length(None) == timedelta(days=28)
    assert rules.mute_length(10) == timedelta(minutes=10)
    assert rules.mute_length(10**9) == timedelta(days=28)


def test_refusal():
    assert rules.refusal(1, 1, 2, 3) == "You can't mute yourself."
    assert rules.refusal(2, 1, 2, 3) == "You can't mute the bot."
    assert rules.refusal(3, 1, 2, 3) == "You can't mute the server owner."
    assert rules.refusal(4, 1, 2, 3) is None


def test_clean_reason():
    assert rules.clean_reason("  ") == "No reason provided"
    assert len(rules.clean_reason("x" * 900)) == rules.MAX_REASON
