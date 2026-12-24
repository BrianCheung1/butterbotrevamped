"""Stats embeds and leaderboards."""

import discord

from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.stats.repository import StatsRepository
from butterbot.features.stats.views import game_stats_embed, work_stats_embed
from tests.fakes import (
    FakeInteraction,
    FakeUser,
    items,
    layout_text,
    pick,
    press,
)


async def test_work_stats_with_no_tools_dont_crash(db):
    repo = StatsRepository(db)
    embed = work_stats_embed(
        FakeUser(), await repo.work_stats(1), await repo.equipped(1)
    )
    assert "🛠️ None" in embed.fields[0].value
    assert "🛠️ None" in embed.fields[1].value


async def test_work_stats_show_an_equipped_tool(db):
    repo = StatsRepository(db)
    await db._create_user_if_not_exists(1)
    await db.connection.execute(
        "UPDATE user_equipped_tools SET pickaxe = 'pickaxe_stone' WHERE user_id = 1"
    )
    await db.connection.commit()
    embed = work_stats_embed(
        FakeUser(), await repo.work_stats(1), await repo.equipped(1)
    )
    assert "Stone Pickaxe (+50%)" in embed.fields[0].value


async def test_game_stats_read_by_column_name(db):
    repo = StatsRepository(db)
    await db._create_user_if_not_exists(1)
    await db.connection.execute(
        "UPDATE user_game_stats SET slots_won = 3, slots_total_won = 1500 WHERE user_id = 1"
    )
    await db.connection.commit()
    embed = game_stats_embed(FakeUser(), await repo.game_stats(1))
    slots = embed.fields[2]
    assert slots.name == "🎰 Slots" and not slots.inline
    assert "3W-0L" in slots.value
    assert "Won $1.5K" in slots.value


async def test_leaderboard_ranks_only_the_servers_members(db):
    economy = EconomyRepository(db)
    # 150 richer players elsewhere would have filled the old global top 100.
    for user_id in range(1000, 1150):
        await economy.set_wallet(user_id, 1_000_000 + user_id)
    await economy.set_wallet(1, 500)
    await economy.set_wallet(2, 900)
    await economy.set_wallet(3, 0)
    rows = await StatsRepository(db).leaderboard("balance", {1, 2, 3})
    assert [(r["user_id"], r["balance"]) for r in rows] == [(2, 900), (1, 500)]


async def test_leaderboard_outside_a_server_is_everyone_top_100(db):
    economy = EconomyRepository(db)
    for user_id in range(1, 151):
        await economy.set_wallet(user_id, user_id)
    rows = await StatsRepository(db).leaderboard("balance")
    assert len(rows) == 100 and rows[0]["user_id"] == 150


class FakeMember:
    def __init__(self, user_id):
        self.display_name = f"P{user_id}"


class FakeGuild:
    def get_member(self, user_id):
        return FakeMember(user_id)


async def test_leaderboard_overview_then_a_board_and_back():
    from butterbot.features.stats.views import (
        BOARD_CHOICES,
        OVERVIEW,
        LeaderboardScreen,
        load_all,
    )

    boards = {
        "balance": [{"user_id": 1, "balance": 50}, {"user_id": 7, "balance": 5}],
        "mining_level": [{"user_id": 2, "mining_level": 9, "mining_xp": 900}] * 25,
    }

    async def load(kind):
        return boards.get(kind, [])

    me = FakeInteraction(FakeUser(7))
    view = LeaderboardScreen(await load_all(load), OVERVIEW, FakeGuild(), load, me)
    await view.open(me)
    [menu] = [c for c in items(view) if isinstance(c, discord.ui.Select)]
    assert [o.value for o in menu.options] == [OVERVIEW, *BOARD_CHOICES]

    overview = layout_text(view)
    assert overview.startswith("## 🏆 Leaderboards")
    assert "Cash in your wallet" not in overview  # in the menu instead
    assert "💰 **Balance** • P1 **$50** • You: #2" in overview
    assert "No one yet" in overview and "Updated <t:" in overview
    assert "Next" not in [getattr(c, "label", None) for c in items(view)]

    await pick(view, "mining_level", FakeInteraction(FakeUser(7)))
    text = layout_text(view)
    assert "Top miners" in text and "Level **9**" in text
    assert "-# Level up with /mine" in text
    assert "Page 1/3 • 25 players • You're not ranked • Updated <t:" in text
    await press(view, "Next", FakeInteraction(FakeUser(7)))
    assert "Page 2/3" in layout_text(view)

    import asyncio

    gate = asyncio.Event()

    async def slow(kind):
        await gate.wait()
        return boards.get(kind, [])

    view.load = slow  # a Next click while another board loads
    switching = asyncio.create_task(pick(view, "balance", FakeInteraction(FakeUser(7))))
    await asyncio.sleep(0)
    await press(view, "Next", FakeInteraction(FakeUser(7)))
    assert "Top miners" in layout_text(view)  # the board that's loaded
    gate.set()
    await switching
    assert "Richest wallets" in layout_text(view)

    await pick(view, OVERVIEW, FakeInteraction(FakeUser(7)))
    assert layout_text(view).startswith("## 🏆 Leaderboards")
    assert "Next" not in [getattr(c, "label", None) for c in items(view)]


async def test_stats_view_disables_the_page_on_screen():
    from butterbot.core import embeds
    from butterbot.features.stats.views import StatsScreen

    async def build(show):
        return None

    view = StatsScreen(1, FakeUser(), "work", build)
    view.page = embeds.info("⛏️ Work stats")
    view.redraw()
    [tabs] = [c for c in view.children if isinstance(c, discord.ui.ActionRow)]
    labels = [b.label for b in tabs.children]
    assert labels == ["Games", "Records", "Heists & steals", "Lottery", "Work"]
    [shown] = [b for b in tabs.children if b.disabled]
    assert shown.label == "Work" and shown.style is discord.ButtonStyle.primary
    others = {b.style for b in tabs.children if not b.disabled}
    assert others == {discord.ButtonStyle.secondary}


async def test_records_page_and_new_leaderboards(db):
    import random
    from datetime import UTC, datetime

    from butterbot.features.gambling.repository import GamblingRepository
    from butterbot.features.gambling.service import GamblingService
    from butterbot.features.stats.views import (
        heist_steal_embed,
        records_embed,
        sparkline,
    )

    repo = StatsRepository(db)
    empty = records_embed(FakeUser(), await repo.records(1), {}, {})
    assert "No games played" in empty.description

    economy = EconomyRepository(db)
    service = GamblingService(
        GamblingRepository(db, economy), economy, random.Random(3)
    )
    await economy.set_wallet(1, 100_000)
    for _ in range(8):
        await service.play_roll(1, 1_000)
    embed = records_embed(
        FakeUser(),
        await repo.records(1),
        await repo.game_stats(1),
        await repo.heist_stats(1),
        now=datetime.now(UTC),
    )
    names = [f.name for f in embed.fields]
    assert names == ["Biggest win", "Biggest loss", "🔥 Streaks", "🎲 Play"]
    assert not any(f.inline for f in embed.fields)
    play = embed.fields[3].value
    assert "Favourite: 🎲 Roll (100% of games)" in play and "Last 7 days: **" in play
    assert "over 8 games" in play

    profit = await repo.leaderboard("gambling_profit")
    stats = await repo.game_stats(1)
    assert profit == [
        {
            "user_id": 1,
            "profit": stats["rolls_total_won"] - stats["rolls_total_lost"],
            "title": None,  # no title shown
            "place": 1,
        }
    ]
    assert (await repo.leaderboard("biggest_win"))[0]["biggest_win_game"] == "roll"
    assert isinstance(await repo.leaderboard("best_win_streak"), list)

    heist = heist_steal_embed(
        FakeUser(), await repo.heist_stats(1), await repo.steal_stats(1)
    )
    assert "**0** joined" in heist.fields[0].value
    assert sparkline([1, 1]) == "▁▁" and sparkline([0, 7]) == "▁█"


async def test_equal_scores_share_a_place_on_the_leaderboards(db):
    from butterbot.features.stats.repository import StatsRepository
    from butterbot.features.stats.views import board_body, rank_of
    from tests.fakes import FakeBot

    bot = FakeBot(db)
    for user_id, balance in [(1, 500), (2, 300), (3, 300), (4, 100)]:
        await bot.economy.repo.set_wallet(user_id, balance)
    rows = await StatsRepository(db).leaderboard("balance")
    assert [r["place"] for r in rows] == [1, 2, 2, 3]
    assert rank_of(rows, 3) == 2 and rank_of(rows, 4) == 3
    body = board_body(rows, "balance", 0, None)
    assert [line.split()[0] for line in body.splitlines()] == ["🥇", "🥈", "🥈", "🥉"]
