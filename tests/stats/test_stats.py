"""Stats embeds and leaderboards."""

from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.stats.repository import StatsRepository
from butterbot.features.stats.views import game_stats_embed, work_stats_embed


class FakeUser:
    display_name = "Tester"
    accent_color = None


async def test_work_stats_with_no_tools_dont_crash(db):
    repo = StatsRepository(db)
    embed = work_stats_embed(
        FakeUser(), await repo.work_stats(1), await repo.equipped(1)
    )
    assert "**Pickaxe:** None - 0.0% Bonus" in embed.fields[0].value
    assert "**Fishing Rod:** None - 0.0% Bonus" in embed.fields[1].value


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
    assert "**Pickaxe:** Stone Pickaxe - 100.0% Bonus" in embed.fields[0].value


async def test_game_stats_read_by_column_name(db):
    repo = StatsRepository(db)
    await db._create_user_if_not_exists(1)
    await db.connection.execute(
        "UPDATE user_game_stats SET slots_won = 3, slots_total_won = 1500 WHERE user_id = 1"
    )
    await db.connection.commit()
    embed = game_stats_embed(FakeUser(), await repo.game_stats(1))
    slots = embed.fields[2]
    assert slots.name == "🎮 Slots"
    assert "**Won**: 3" in slots.value
    assert "**Winnings**: $1.5K" in slots.value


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
