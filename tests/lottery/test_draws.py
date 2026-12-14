"""The draw seen from the cog: announced to every server, each winner told by
DM, live panels refreshed; and panels that can't be edited dropped quietly."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.lottery.cog import ANNOUNCE_IN, Lottery
from butterbot.features.lottery.repository import LotteryRepository
from butterbot.features.lottery.service import LotteryService
from tests.fakes import FakeChannel, FakeInteraction, FakeMessage, FakeUser, http_error
from tests.lottery.test_lottery import Rigged

DAY = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)


class Channels:
    """Records what the cog broadcasts."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, object]] = []

    async def broadcast(self, bot, key, embed, view=None) -> None:
        self.sent.append((key, embed))


class DmUser(FakeUser):
    def __init__(self, user_id: int, fail: bool = False) -> None:
        super().__init__(user_id)
        self.fail, self.dms = fail, []

    async def send(self, **kwargs) -> None:
        if self.fail:
            raise http_error("Cannot send messages to this user")
        self.dms.append(kwargs)


class BrokenMessage(FakeMessage):
    """A panel whose message was deleted: every edit fails."""

    async def edit(self, **kwargs) -> None:
        raise http_error("Unknown Message", 404)


@pytest.fixture
async def setup(db):
    economy = EconomyRepository(db)
    now = [DAY]
    # Rolls 0 and 1 hit: player 1's ticket and player 2's ticket.
    service = LotteryService(
        LotteryRepository(db, economy), Rigged(hits={0, 1}), lambda: now[0]
    )
    for user_id in (1, 2):
        await economy.set_wallet(user_id, 200_000)
    users = {1: DmUser(1), 2: DmUser(2, fail=True)}

    async def fetch_user(user_id):
        return users[user_id]

    bot = SimpleNamespace(
        lottery=service,
        active_blackjack_players=set(),
        channels=Channels(),
        fetch_user=fetch_user,
    )
    return Lottery(bot), service, now, users


async def open_panel(cog, channel_id=5):
    await cog.lottery.callback(
        cog, FakeInteraction(FakeUser(1), FakeChannel(channel_id))
    )
    return cog.live[channel_id].message


async def test_nothing_due_announces_nothing(setup):
    cog, service, _, _ = setup
    await service.buy(1, 1)
    await cog.hold_draws()  # tonight's draw hasn't happened yet
    assert cog.bot.channels.sent == []


async def test_a_draw_is_announced_and_every_winner_told(setup):
    cog, service, now, users = setup
    await service.buy(1, 1)
    await service.buy(2, 1)
    panel = await open_panel(cog)
    now[0] = DAY + timedelta(days=1)

    await cog.midnight_draw.coro(cog)
    [(key, embed)] = cog.bot.channels.sent
    assert key == ANNOUNCE_IN
    # Player 1 gets the announcement by DM; player 2's DMs are closed, which
    # is logged and doesn't stop the draw.
    assert users[1].dms == [{"embed": embed}]
    assert users[2].dms == []
    [edit] = panel.edits  # the live panel moves on to the new day
    assert "embed" in edit and "view" not in edit

    await cog.hold_draws()  # each draw happens once
    assert len(cog.bot.channels.sent) == 1


async def test_a_panel_that_cant_be_edited_stops_being_updated(setup):
    cog, _, _, _ = setup
    good = await open_panel(cog, 5)
    await open_panel(cog, 6)
    cog.live[6].message = BrokenMessage()

    before = cog.last_change
    await cog.refresh()
    assert list(cog.live) == [5]
    assert len(good.edits) == 1
    assert cog.last_change >= before


async def test_closing_skips_broken_panels_and_forgets_them_all(setup):
    cog, _, _, _ = setup
    good = await open_panel(cog, 5)
    await open_panel(cog, 6)
    cog.live[6].message = BrokenMessage()

    await cog.close_all()
    assert cog.live == {}
    [edit] = good.edits
    assert edit["view"] is None
    assert "stopped updating" in edit["embed"].footer.text

    await cog.close_all()  # nothing left: no more edits
    assert len(good.edits) == 1


async def test_refresh_with_no_panels_only_marks_the_change(setup):
    cog, _, _, _ = setup
    cog.last_change = DAY - timedelta(hours=1)
    await cog.refresh()
    assert cog.last_change > DAY - timedelta(hours=1)
