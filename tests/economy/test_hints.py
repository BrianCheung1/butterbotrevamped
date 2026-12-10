"""Money hints on refusals: bank first, then /daily, else /mine and /fish."""

from datetime import UTC, datetime, timedelta

from butterbot.features.economy import errors
from butterbot.features.economy.hints import explain, money_hint
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.steal.errors import ThiefTooPoor
from butterbot.features.work.errors import LevelTooLow, UnknownItem

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def test_points_to_the_bank_when_it_has_money():
    assert money_hint(48_000, None, NOW) == (
        "-# 💡 You have $48,000 in /bank • /daily is ready"
    )


def test_points_to_work_when_the_bank_is_empty():
    later = NOW + timedelta(hours=12)
    hint = money_hint(0, later, NOW)
    assert hint.startswith("-# 💡 Earn money with /mine or /fish • /daily <t:")
    assert money_hint(0, NOW - timedelta(seconds=1), NOW).endswith("/daily is ready")


async def test_hint_reads_the_bank_and_todays_claim(db):
    economy = EconomyRepository(db)
    await economy.set_wallet(1, 0)
    text = await explain(economy, 1, errors.NothingAvailable())
    assert text == (
        "You don't have any money for that.\n"
        "-# 💡 Earn money with /mine or /fish • /daily is ready"
    )
    await economy.claim_daily(1, 2_000, 1, None, datetime.now(UTC))
    text = await explain(economy, 1, errors.InsufficientFunds(5))
    assert "/daily <t:" in text and "you have $5" in text


async def test_only_money_errors_get_a_hint(db):
    economy = EconomyRepository(db)
    assert await explain(economy, 1, errors.InvalidAmount()) == (
        "The amount must be more than 0."
    )
    assert "\n-# 💡" in await explain(economy, 1, ThiefTooPoor())
    assert "\n-# 💡" in await explain(economy, 1, errors.LastBetTooBig(10, 5))


def test_shop_errors_say_where_to_go():
    assert "/shop" in UnknownItem().message
    assert "/shop" in errors.BankFull(10, 10).message
    assert LevelTooLow("fishing_level", 5, 2, "Rod").message.endswith(
        "-# 💡 Level up with /fish"
    )
    assert LevelTooLow("mining_level", 5, 2, "Pick").message.endswith("/mine")
