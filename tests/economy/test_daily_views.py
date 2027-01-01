"""/daily when it's already been claimed today: a private card with the
streak, tomorrow's reward, the wallet and the lottery tickets."""

from datetime import UTC, datetime
from types import SimpleNamespace

from butterbot.core.embeds import Color
from butterbot.features.economy import rules, views
from butterbot.features.economy.repository import BankAccount
from butterbot.features.economy.service import DailyClaim, Profile
from tests.fakes import layout_text

USER = SimpleNamespace(
    id=1, display_name="Tester", display_avatar=SimpleNamespace(url="https://x")
)
NEXT = datetime(2026, 12, 11, tzinfo=UTC)


def profile(streak: int) -> Profile:
    return Profile(12_345, BankAccount(0, 1_000_000, 1), streak)


def test_already_claimed_shows_when_to_come_back_and_the_streak():
    text = layout_text(views.already_claimed_card(NEXT, profile(4)))
    assert "## ⏳ Already claimed today" in text
    assert f"**⏳ Next claim** <t:{int(NEXT.timestamp())}:R>" in text
    base, bonus = rules.daily_reward(4)
    assert "**🔥 Streak** **4 days**" in text  # no bar beside it
    assert f"pays ${base + bonus:,}" in text
    assert "**💰 Wallet** **$12,345**" in text


def test_already_claimed_at_the_max_streak():
    assert "max bonus" in layout_text(views.already_claimed_card(NEXT, profile(40)))


def test_the_best_streak_shows_once_the_streak_is_below_it():
    assert "• best 9 days" in views.streak_text(2, 9, NEXT)
    assert "best" not in views.streak_text(9, 9, NEXT)


def test_a_claim_says_what_it_paid_in_one_line():
    claim = DailyClaim(2_000, 1_000, 2, 5_000, False, NEXT)
    text = layout_text(views.daily_card(claim))
    assert "You got **$3,000** • $2,000 + $1,000 streak bonus" in text
    assert "**💰 Wallet** **$5,000** (+$3,000)" in text
    plain = layout_text(views.daily_card(DailyClaim(2_000, 0, 1, 5_000, False, NEXT)))
    assert "You got **$2,000**\n" in plain  # no bonus: no sum


def test_a_reset_streak_is_a_warning():
    claim = DailyClaim(1_000, 0, 1, 5_000, True, NEXT)
    card = views.daily_card(claim).children[0]
    assert "streak started over" in layout_text(views.daily_card(claim))
    assert card.accent_colour == Color.WARNING
