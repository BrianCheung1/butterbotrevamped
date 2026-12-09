"""Work and shop rules, with no database."""

import random

from butterbot.features.work import rules
from butterbot.features.work.rules import WorkType


def test_pay_adds_level_and_tool_bonus():
    p = rules.pay(100, level=5, tool_bonus_pct=0.5)
    assert (p.level_bonus, p.tool_bonus, p.total) == (50, 50, 200)


def test_pay_with_no_level_or_tool_is_the_base_value():
    assert rules.pay(80, level=0, tool_bonus_pct=0.0).total == 80


def test_xp_buff_doubles_xp():
    assert rules.xp_gain(7, 2.0) == (7, 14)
    assert rules.xp_gain(7, 1.0) == (0, 7)


def test_xp_curve():
    assert rules.next_level_xp(1) == 100
    assert rules.next_level_xp(4) == 3200


def test_captcha_penalty_doubles_then_caps_at_an_hour():
    assert [rules.captcha_penalty(n) for n in (1, 2, 3, 4, 5, 6)] == [
        300,
        600,
        1200,
        2400,
        3600,
        3600,
    ]


def test_captcha_threshold_is_20_to_30():
    rng = random.Random(1)
    assert all(20 <= rules.captcha_threshold(rng) <= 30 for _ in range(200))


def test_roll_catch_picks_an_item_from_its_tier():
    rng = random.Random(3)
    for kind in WorkType:
        catch = rules.roll_catch(kind, rng)
        tier = next(t for t in kind.tiers.values() if catch.item in t["items"])
        low, high = tier["value_range"]
        assert low <= catch.value <= high
        assert 5 <= catch.xp <= 10


def test_catalog_keys_and_tool_names():
    keys = dict(rules.all_items())
    assert {"bank_upgrade", "pickaxe_wooden", "fishingrod_wooden"} <= set(keys)
    assert "exp_exp_boost_50" in keys
    assert rules.is_tool("pickaxe_stone")
    assert not rules.is_tool("bank_upgrade")
    assert rules.tool_bonus("pickaxe_wooden") == 0.5
    assert rules.tool_bonus(None) == 0.0
    assert rules.tool_display_name("fishingrod_stone") == "Stone Fishing Rod"


def test_bank_upgrade_price_grows_with_level():
    assert rules.bank_upgrade_price(1) == 500_000
    assert rules.bank_upgrade_price(3) == 1_500_000
