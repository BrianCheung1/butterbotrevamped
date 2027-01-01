"""/daily when it's already been claimed today: a private card with the
streak, tomorrow's reward, the wallet and the lottery tickets."""

from datetime import UTC, datetime
from types import SimpleNamespace

import discord

from butterbot.features.economy import rules, views
from butterbot.features.economy.repository import BankAccount
from butterbot.features.economy.service import Profile
from tests.fakes import facts

USER = SimpleNamespace(
    id=1, display_name="Tester", display_avatar=SimpleNamespace(url="https://x")
)
NEXT = datetime(2026, 12, 11, tzinfo=UTC)


def profile(streak: int) -> Profile:
    return Profile(12_345, BankAccount(0, 1_000_000, 1), streak)


def test_already_claimed_shows_when_to_come_back_and_the_streak():
    embed = views.already_claimed_embed(USER, NEXT, profile(4))
    assert embed.title.endswith("Already claimed today")
    assert embed.description.startswith("Come back <t:")
    assert f"<t:{int(NEXT.timestamp())}:R>" in embed.description
    found = facts(embed)
    base, bonus = rules.daily_reward(4)
    assert found["🔥 Streak"] == "**4 days**"  # no bar beside it
    assert f"-# Tomorrow's daily: ${base + bonus:,}" in embed.description
    assert found["💰 Wallet"] == "**$12,345**"


def test_already_claimed_at_the_max_streak():
    embed = views.already_claimed_embed(USER, NEXT, profile(40))
    assert "Max streak bonus reached" in embed.description


def test_the_best_streak_shows_once_the_streak_is_below_it():
    embed = discord.Embed()
    views.streak_lines(embed, 2, best=9)
    assert "• best 9 days" in embed.description
    current = discord.Embed()
    views.streak_lines(current, 9, best=9)
    assert "best" not in current.description
