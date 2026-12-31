"""Lottery stats: tickets, spending and jackpots on /stats, the lottery
winnings board, gambling profit, and past jackpots on the public panel."""

import random
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.lottery.repository import LotteryRepository
from butterbot.features.lottery.service import LotteryService
from butterbot.features.lottery.views import public_card
from butterbot.features.stats.repository import StatsRepository
from butterbot.features.stats.views import lottery_stats_page
from tests.fakes import layout_text

DAY = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
USER = SimpleNamespace(
    id=1, display_name="Tester", display_avatar=SimpleNamespace(url="https://x")
)


class HitsOnce(random.Random):
    """Player 1's first ticket hits on the first draw; nothing else ever does."""

    def __init__(self):
        super().__init__(0)
        self.rolls = 0

    def randrange(self, n):
        self.rolls += 1
        return 0 if self.rolls == 1 else 1


async def test_lottery_stats_and_boards(db):
    economy = EconomyRepository(db)
    now = [DAY]
    lottery = LotteryService(LotteryRepository(db, economy), HitsOnce(), lambda: now[0])
    stats = StatsRepository(db)
    for user_id in (1, 2):
        await economy.set_wallet(user_id, 200_000)

    assert (
        "No lottery tickets yet"
        in lottery_stats_page(await stats.lottery_stats(1)).headline
    )

    await lottery.buy(1, 10)
    await lottery.buy(2, 20)
    await lottery.daily_ticket(1)
    await lottery.use_free(1, 1)
    now[0] = DAY + timedelta(days=1)
    [result] = await lottery.draw_due()
    assert result.draw.winners == ((1, 265_000),)  # 250k + 30 tickets x $500
    await lottery.buy(1, 5)  # into tomorrow's draw

    mine = await stats.lottery_stats(1)
    assert mine == {
        "tickets_bought": 15,
        "free_tickets_used": 1,
        "draws_entered": 2,
        "spent": 15_000,
        "jackpots_won": 1,
        "total_won": 265_000,
        "biggest_win": 265_000,
        "last_win_date": "2026-12-10",
    }
    page = lottery_stats_page(mine)
    assert page.headline == "**16** tickets in **2 draws** • Net **+$250,000**"
    lines = layout_text(page.body).splitlines()
    assert lines[0] == "🎟️ Tickets • **15** bought • 1 free"
    assert lines[1] == "💎 Jackpots • **1** won • biggest $265,000"
    assert lines[2] == "📅 Last jackpot • <t:1796947200:D>"  # 12-11 00:00
    assert lines[3].endswith("won $265,000 • spent $15,000")

    assert (await stats.lottery_stats(2))["jackpots_won"] == 0
    board = await stats.leaderboard("lottery_winnings")
    assert [(r["user_id"], r["won"], r["jackpots"]) for r in board] == [(1, 265_000, 1)]

    # Lottery players count in gambling profit, even with no other games.
    await db.connection.execute(
        "INSERT OR IGNORE INTO user_game_stats (user_id) VALUES (1)"
    )
    await db.connection.execute(
        "INSERT OR IGNORE INTO user_game_stats (user_id) VALUES (2)"
    )
    await db.connection.commit()
    profit = {
        r["user_id"]: r["profit"] for r in await stats.leaderboard("gambling_profit")
    }
    assert profit == {1: 250_000, 2: -20_000}

    winners = await lottery.jackpot_winners()
    assert winners == [("2026-12-10", 1, 265_000)]
    panel = layout_text(public_card(await lottery.status(0), [], winners=winners))
    # A Discord date: the midnight (UTC) that ended the draw's day.
    when = int(datetime(2026, 12, 11, tzinfo=UTC).timestamp())
    assert f"**🏆 Past jackpots**\n<@1> won **$265,000** • <t:{when}:D>" in panel
