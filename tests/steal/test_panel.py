"""The /steal panel: rules text, the target menu, the preview and a steal."""

import random
from types import SimpleNamespace

import pytest

from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.steal import config, rules
from butterbot.features.steal.panel import StealPanel, how_it_works, target_label
from butterbot.features.steal.repository import StealRepository
from butterbot.features.steal.service import StealService
from tests.fakes import FakeGuild, FakeInteraction, FakeUser, layout_text, pick, press

THIEF, RICH, POOR, BOT = 1, 2, 3, 4


class Member(SimpleNamespace):
    pass


def member(user_id, bot=False):
    return Member(
        id=user_id, bot=bot, display_name=f"P{user_id}", mention=f"<@{user_id}>",
        display_avatar=SimpleNamespace(url="https://example.com/a.png"),
        accent_color=None,
    )  # fmt: skip


@pytest.fixture
async def setup(db):
    economy = EconomyRepository(db)
    for user_id, wallet in [(THIEF, 500_000), (RICH, 2_000_000), (POOR, 50_000),
                            (BOT, 9_000_000)]:  # fmt: skip
        await economy.set_wallet(user_id, wallet)
    service = StealService(StealRepository(db, economy), random.Random(4))
    guild = FakeGuild(member(THIEF), member(RICH), member(POOR), member(BOT, bot=True))
    panel = StealPanel(service, guild, guild.members[0])
    await panel.refresh()
    return panel, economy


def test_rules_text_uses_the_real_numbers():
    text = how_it_works()
    assert "**40%**, rising to **60%**" in text
    assert "**5%–20%**" in text and "usually 5%–7.5%" in text
    assert "**1.5×**" in text and "$100,000+" in text
    assert "wait 1 hour" in text and "safe for 3 hours" in text


def test_take_range_respects_every_cap():
    # 2M wallet: 1.1M counts; 5% = 55k, 7.5% = 82.5k, 20% = 220k.
    assert rules.take_range(2_000_000, 10**9) == (55_000, 82_500, 220_000)
    # A thief with 150k can only try for what they could pay back: 100k.
    assert rules.take_range(2_000_000, 150_000)[2] == 100_000
    assert rules.take_range(50_000_000, 10**9)[2] == config.MAX_TAKE


async def test_menu_lists_only_players_you_can_rob(setup):
    panel, _ = setup
    assert [t.user_id for t in panel.targets] == [RICH]
    assert panel.blocked is None
    option = panel.menu.options[0]
    assert option.label == "P2" and option.description == target_label(panel.targets[0])
    assert option.description.startswith("48% • usually $55K–$82.5K • risk up to")


def click() -> FakeInteraction:
    return FakeInteraction(FakeUser(THIEF))


async def test_the_panel_shows_rules_wallet_and_who_is_protected(setup):
    panel, _ = setup
    text = layout_text(panel)
    assert "## 🕵️ Steal" in text and "✅ Ready to steal" in text
    assert "$500,000" in text and "1 player you can rob" in text


async def test_preview_then_steal_posts_the_result(setup):
    panel, economy = setup
    await pick(panel, str(RICH), c := click())
    preview = layout_text(c.edits[0]["view"])
    assert "## Steal from them?" in preview and "**🎯 Chance** 48%" in preview
    assert [b.label for b in panel.walk_children() if hasattr(b, "label")] == [
        "Steal",
        "Back",
    ]
    await press(panel, "Back", c := click())
    assert "## 🕵️ Steal" in layout_text(c.edits[0]["view"])

    await pick(panel, str(RICH), click())
    before = await economy.wallet(RICH)
    await press(panel, "Steal", c := click())
    assert await economy.wallet(RICH) != before
    assert len(c.followups) == 1  # the public result
    assert panel.notice.startswith(("✅ You stole", "🚨 Caught!"))
    assert panel.notice in layout_text(c.edits[0]["view"])
    assert panel.ready_at is not None and "steal again" in panel.blocked
    assert panel.menu.disabled


async def test_too_poor_to_steal_gets_a_money_hint(setup):
    panel, economy = setup
    await economy.set_wallet(THIEF, 10)
    await panel.refresh()
    assert panel.blocked.startswith("You need $100,000 in your wallet")
    assert "-# 💡" in panel.blocked and panel.menu.disabled


async def test_a_second_click_on_steal_does_not_steal_again(setup):
    panel, economy = setup
    await pick(panel, str(RICH), click())
    steal = next(b for b in panel.walk_children() if getattr(b, "label", "") == "Steal")
    await steal.callback(first := click())
    after = await economy.wallet(RICH)
    await steal.callback(second := click())  # the same button, pressed again
    assert await economy.wallet(RICH) == after
    assert len(first.followups) == 1 and not second.followups
    assert panel.notice.startswith(("✅ You stole", "🚨 Caught!"))
