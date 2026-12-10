"""The /steal panel: rules text, the target menu, the preview and a steal."""

import random
from types import SimpleNamespace

import pytest

from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.steal import config, rules
from butterbot.features.steal.panel import StealPanel, how_it_works, target_label
from butterbot.features.steal.repository import StealRepository
from butterbot.features.steal.service import StealService

THIEF, RICH, POOR, BOT = 1, 2, 3, 4


class Member(SimpleNamespace):
    pass


def member(user_id, bot=False):
    return Member(
        id=user_id, bot=bot, display_name=f"P{user_id}", mention=f"<@{user_id}>",
        display_avatar=SimpleNamespace(url="https://example.com/a.png"),
        accent_color=None,
    )  # fmt: skip


class Guild:
    def __init__(self, *members):
        self.members = list(members)

    def get_member(self, user_id):
        return next((m for m in self.members if m.id == user_id), None)


class Click:
    def __init__(self):
        self.user = SimpleNamespace(id=THIEF)
        self.edits, self.sent = [], []
        self.response = SimpleNamespace(edit_message=self._edit)
        self.followup = SimpleNamespace(send=self._send)

    async def _edit(self, **kwargs):
        self.edits.append(kwargs)

    async def _send(self, **kwargs):
        self.sent.append(kwargs)
        return SimpleNamespace()


@pytest.fixture
async def setup(db):
    economy = EconomyRepository(db)
    for user_id, wallet in [(THIEF, 500_000), (RICH, 2_000_000), (POOR, 50_000),
                            (BOT, 9_000_000)]:  # fmt: skip
        await economy.set_wallet(user_id, wallet)
    service = StealService(StealRepository(db, economy), random.Random(4))
    guild = Guild(member(THIEF), member(RICH), member(POOR), member(BOT, bot=True))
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


async def test_preview_then_steal_posts_the_result(setup, monkeypatch):
    panel, economy = setup
    # What Discord sends when the thief picks someone.
    monkeypatch.setattr(type(panel.menu), "values", property(lambda s: [str(RICH)]))
    await panel._choose(click := Click())
    preview = click.edits[0]["embed"]
    assert preview.title.endswith("Steal from them?")
    assert [c.label for c in panel.children] == ["Steal", "Back"]

    before = await economy.wallet(RICH)
    await panel._steal(click := Click())
    assert await economy.wallet(RICH) != before
    assert len(click.sent) == 1  # the public result
    assert panel.ready_at is not None and "steal again" in panel.blocked
    assert panel.menu.disabled


async def test_too_poor_to_steal_gets_a_money_hint(setup):
    panel, economy = setup
    await economy.set_wallet(THIEF, 10)
    await panel.refresh()
    assert panel.blocked.startswith("You need $100,000 in your wallet")
    assert "-# 💡" in panel.blocked and panel.menu.disabled
