"""The lottery cog over a test database: a service on a clock the test moves,
and players 1 and 2 with $200,000 each."""

import random
from datetime import UTC, datetime

import pytest

from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.lottery.cog import Lottery
from butterbot.features.lottery.repository import LotteryRepository
from butterbot.features.lottery.service import LotteryService
from butterbot.features.lottery.views import PublicPanel
from tests.fakes import FakeBot

DAY = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)


@pytest.fixture
def make_lottery(db):
    """make_lottery(rng=None) -> (cog, service, now): set now[0] to move the clock."""

    async def make(rng: random.Random | None = None):
        economy = EconomyRepository(db)
        now = [DAY]
        service = LotteryService(
            LotteryRepository(db, economy), rng or random.Random(0), lambda: now[0]
        )
        for user_id in (1, 2):
            await economy.set_wallet(user_id, 200_000)
        bot = FakeBot(db)
        bot.lottery = service
        return Lottery(bot), service, now

    return make


def public_panel(cog: Lottery) -> PublicPanel:
    """A public panel wired to the cog, as /lottery posts it."""
    return cog._public_panel()
