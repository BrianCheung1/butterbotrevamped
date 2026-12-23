from datetime import timedelta

from butterbot.features.moderation import rules


def test_mute_length():
    assert rules.mute_length(None) == timedelta(hours=1)
    assert rules.mute_length(10) == timedelta(minutes=10)
    assert rules.mute_length(10**9) == timedelta(days=28)


def test_refusal():
    assert rules.refusal(1, 1, 2, 3) == "You can't mute yourself."
    assert rules.refusal(2, 1, 2, 3) == "You can't mute the bot."
    assert rules.refusal(3, 1, 2, 3) == "You can't mute the server owner."
    assert rules.refusal(4, 1, 2, 3) is None
    assert rules.refusal(1, 1, 2, 3, action="unmute") == "You can't unmute yourself."
    assert "above yours" in rules.refusal(4, 1, 2, 3, outranked=True)


class Role:
    def __init__(self, position: int) -> None:
        self.position = position

    def __ge__(self, other: "Role") -> bool:
        return self.position >= other.position


class Member:
    def __init__(self, user_id: int, position: int) -> None:
        self.id, self.top_role = user_id, Role(position)


def interaction(moderator: Member, owner_id: int = 99):
    from types import SimpleNamespace

    guild = SimpleNamespace(owner_id=owner_id, get_member=lambda _id: moderator)
    client = SimpleNamespace(owner_id=None)
    return SimpleNamespace(user=moderator, guild=guild, client=client)


def test_mods_cant_act_on_equal_or_higher_roles():
    from butterbot.features.moderation.cog import outranks

    mod = Member(5, position=3)
    assert not outranks(Member(6, 2), interaction(mod))
    assert outranks(Member(6, 3), interaction(mod))
    assert outranks(Member(6, 4), interaction(mod))
    # The server owner and the bot owner (OWNER_ID=1 in tests) are exempt.
    assert not outranks(Member(6, 4), interaction(mod, owner_id=5))
    assert not outranks(Member(6, 4), interaction(Member(1, 0)))


def test_clean_reason():
    assert rules.clean_reason("  ") == "No reason provided"
    assert len(rules.clean_reason("x" * 900)) == rules.MAX_REASON


def test_every_mute_choice_fits_discord():
    assert rules.DURATIONS[-1][1] == rules.MAX_MINUTES
    assert all(1 <= m <= rules.MAX_MINUTES for _, m in rules.DURATIONS)
    assert len(rules.DURATIONS) <= 25  # Discord's most choices
