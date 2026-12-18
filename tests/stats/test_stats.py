"""Stats embeds and leaderboards."""

import discord

from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.stats.repository import StatsRepository
from butterbot.features.stats.views import game_stats_embed, work_stats_embed
from tests.fakes import FakeInteraction, FakeUser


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
        LeaderboardView,
        load_all,
    )

    boards = {
        "balance": [{"user_id": 1, "balance": 50}, {"user_id": 7, "balance": 5}],
        "mining_level": [{"user_id": 2, "mining_level": 9, "mining_xp": 900}] * 25,
    }

    async def load(kind):
        return boards.get(kind, [])

    me = FakeInteraction(FakeUser(7))
    view = LeaderboardView(await load_all(load), OVERVIEW, FakeGuild(), load, me)
    options = [o.value for o in view.board_select.options]
    assert options == [OVERVIEW, *BOARD_CHOICES]

    overview = view.generate_embed()
    fields = {f.name: f.value for f in overview.fields}
    assert len(fields) == len(BOARD_CHOICES)
    assert "Cash in your wallet" in fields["💰 Balance"]
    assert "🥇 P1 — **$50** • You: #2" in fields["💰 Balance"]
    assert "No one yet" in fields["🏦 Bank balance"]
    assert view.first_button not in view.children  # no pages on the overview

    await view._switch(pick := FakeInteraction(values=["mining_level"]))
    embed = pick.edits[0]["embed"]
    assert "Top miners" in embed.title and "Level **9**" in embed.description
    assert embed.description.startswith("-# Level up with /mine")
    assert view.max_page == 2 and view.first_button in view.children

    await view._switch(pick := FakeInteraction(values=[OVERVIEW]))
    assert pick.edits[0]["embed"].title == "🏆 Leaderboards"
    assert view.first_button not in view.children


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
        }
    ]
    assert (await repo.leaderboard("biggest_win"))[0]["biggest_win_game"] == "roll"
    assert isinstance(await repo.leaderboard("best_win_streak"), list)

    heist = heist_steal_embed(
        FakeUser(), await repo.heist_stats(1), await repo.steal_stats(1)
    )
    assert "**0** joined" in heist.fields[0].value
    assert sparkline([1, 1]) == "▁▁" and sparkline([0, 7]) == "▁█"
