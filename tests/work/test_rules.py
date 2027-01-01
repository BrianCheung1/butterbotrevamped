"""Work and shop rules, with no database."""

import random

from butterbot.features.work import rules
from butterbot.features.work.rules import WorkType


def test_pay_adds_level_and_tool_bonus():
    p = rules.pay(100, level=5, tool_bonus_pct=0.5)
    assert (p.level_bonus, p.tool_bonus, p.total) == (10, 50, 160)


def test_pay_with_no_level_or_tool_is_the_base_value():
    assert rules.pay(80, level=0, tool_bonus_pct=0.0).total == 80


def test_xp_curve():
    assert rules.xp_for_level(1) == 0
    assert rules.next_level_xp(1) == 52
    assert rules.level_for_xp(51) == 1 and rules.level_for_xp(52) == 2
    for level in (2, 10, 37, 70):
        assert rules.level_for_xp(rules.xp_for_level(level)) == level
        assert rules.level_for_xp(rules.xp_for_level(level) - 1) == level - 1


def test_reaching_max_tool_level_takes_months_not_years():
    per_click = 7.5  # average XP a click
    clicks = {lvl: rules.xp_for_level(lvl) / per_click for lvl in (10, 30, 50, 70)}
    assert 900 <= clicks[10] <= 1_500
    assert 12_000 <= clicks[30] <= 20_000
    assert 40_000 <= clicks[50] <= 60_000
    assert 100_000 <= clicks[70] <= 115_000


def test_each_tool_pays_for_itself_in_two_to_three_hours():
    # About 1,200 clicks an hour at the 128.75 average catch value.
    per_hour = 1_200 * 128.75
    for tool_type in ("pickaxe", "fishingrod"):
        previous = 0.0
        for key, data in rules.all_items():
            if not key.startswith(f"{tool_type}_"):
                continue
            hours = data["price"] / ((data["bonus"] - previous) * per_hour)
            assert 1.8 <= hours <= 3.1, (key, hours)
            assert data["bonus"] > previous, key  # every tier is an upgrade
            previous = data["bonus"]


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


def test_right_answers_push_the_captcha_10_clicks_further_up_to_60_to_70():
    rng = random.Random(1)
    for passed, (low, high) in [(1, (30, 40)), (4, (60, 70)), (9, (60, 70))]:
        picks = [rules.captcha_threshold(rng, passed) for _ in range(200)]
        assert all(low <= n <= high for n in picks)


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
    assert rules.is_tool("pickaxe_stone")
    assert not rules.is_tool("bank_upgrade")
    assert rules.tool_bonus("pickaxe_wooden") == 0.25
    assert rules.tool_bonus("fishingrod_stone") == 0.5  # was 0.2, below wooden
    assert rules.tool_bonus(None) == 0.0
    assert rules.tool_display_name("fishingrod_stone") == "Stone Fishing Rod"


def test_bank_upgrade_price_is_a_quarter_of_the_space_it_adds():
    assert rules.bank_upgrade_price(1) == 250_000  # $1M -> $2M
    assert rules.bank_upgrade_price(3) == 1_000_000  # $4M -> $8M


def test_screens_show_the_real_level_bonus():
    """2% a level, as paid; the screens once said 10%."""
    from butterbot.features.work import views
    from butterbot.features.work.repository import WorkRecord
    from butterbot.features.work.service import WorkResult
    from tests.fakes import FakeUser

    assert views.level_bonus_pct(20) == round(20 * rules.LEVEL_BONUS * 100) == 40
    record = WorkRecord(20, 0, 100, True, rules.pay(100, 20, 0.0), 1_000)
    result = WorkResult(
        rules.WorkType.MINING, rules.Catch("Coal", 100, 5), record, None
    )
    earnings = views.work_embed(FakeUser(), result).description
    assert "Level 40%  +$40" in earnings
    assert "\nCoal       $100\n" in earnings  # the find, not "Catch"
    assert "**40%**" in views.level_up_embed(FakeUser(), result).description


def test_a_find_without_bonuses_says_its_worth_in_the_line():
    """No bonuses: no table that only repeats the pay. The wallet follows
    the pay, then the level and tool after a blank line."""
    from butterbot.features.work import views
    from butterbot.features.work.repository import WorkRecord
    from butterbot.features.work.service import WorkResult
    from tests.fakes import FakeUser

    record = WorkRecord(0, 0, 100, True, rules.pay(100, 0, 0.0), 1_000)
    result = WorkResult(
        rules.WorkType.MINING, rules.Catch("Coal", 100, 5), record, None
    )
    text = views.work_embed(FakeUser(), result).description
    assert text.startswith("You mined a **Coal** worth **$100**!\n💰 Wallet")
    assert "```" not in text
    money_part, level_part = text.split("\n\n")
    assert "Level 0" in level_part and "Tool" in level_part
