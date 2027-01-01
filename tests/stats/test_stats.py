"""/stats pages and leaderboards."""

import discord

from butterbot.core import embeds
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.stats.repository import StatsRepository
from butterbot.features.stats.views import (
    game_stats_page,
    page_items,
    work_stats_page,
)
from tests.fakes import (
    FakeInteraction,
    FakeUser,
    items,
    layout_text,
    pick,
    press,
    redrawn,
)


async def test_work_stats_with_no_tools_dont_crash(db):
    repo = StatsRepository(db)
    page = work_stats_page(await repo.work_stats(1), await repo.equipped(1))
    lines = layout_text(page.body).splitlines()
    assert sum(line.endswith("🛠️ no tool") for line in lines) == 2


async def test_work_stats_show_an_equipped_tool(db):
    repo = StatsRepository(db)
    await db._create_user_if_not_exists(1)
    await db.connection.execute(
        "UPDATE user_equipped_tools SET pickaxe = 'pickaxe_stone' WHERE user_id = 1"
    )
    await db.connection.commit()
    page = work_stats_page(await repo.work_stats(1), await repo.equipped(1))
    text = layout_text(page.body)
    assert "⛏️ Mining • **0** / " in text and "\n🛠️ Stone Pickaxe • +50% pay" in text
    table = text.split("```")[1]
    assert table.splitlines()[1].split() == ["Job", "Lvl", "Trips", "Earned"]
    assert all(len(line) <= embeds.TABLE_WIDTH for line in table.splitlines())


async def test_game_stats_read_by_column_name(db):
    repo = StatsRepository(db)
    await db._create_user_if_not_exists(1)
    await db.connection.execute(
        "UPDATE user_game_stats SET slots_won = 3, slots_total_won = 1500 WHERE user_id = 1"
    )
    await db.connection.commit()
    await db.connection.execute(
        "UPDATE user_game_stats SET slots_played = 4 WHERE user_id = 1"
    )
    await db.connection.commit()
    page = game_stats_page(await repo.game_stats(1))
    assert page.headline == "**4** played • 75% won • Net **+$1,500**"
    text = layout_text(page_items(FakeUser(), page))
    assert "## 🎲 " in text and "\n-# Games\n" in text
    slots = next(x for x in text.split("```")[1].splitlines() if x.startswith("Slots"))
    assert slots.split() == ["Slots", "4", "75%", "+$1.5K"]
    assert "Won $1.5K • Lost $0" in text
    assert text.endswith(
        "-# Gambling profit on /leaderboard also counts heists and the lottery"
    )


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
    """/leaderboard is lasting (decision 0015): each click draws the screen
    its button names, for its owner only."""
    from types import SimpleNamespace

    from butterbot.core import lasting
    from butterbot.features.stats.views import (
        BOARD_CHOICES,
        LIST_KEY,
        OVERVIEW,
        leaderboard_post,
        load_all,
        read_list_state,
    )

    boards = {
        "balance": [{"user_id": 1, "balance": 50}, {"user_id": 7, "balance": 5}],
        "mining_level": [{"user_id": 2, "mining_level": 9, "mining_xp": 900}] * 25,
    }

    async def load(kind):
        return boards.get(kind, [])

    async def render(interaction, owner, state):
        kind, page = read_list_state(state)
        return leaderboard_post(kind, await load_all(load), FakeGuild(), page, owner)

    lasting.register(SimpleNamespace(add_dynamic_items=lambda *_: None), LIST_KEY,
                     render)  # fmt: skip
    view = leaderboard_post(OVERVIEW, await load_all(load), FakeGuild(), 0, 7)
    [menu] = [c.item for c in items(view) if isinstance(c, lasting.Choose)]
    assert [o.value for o in menu.options] == [
        f"{k}.0" for k in [OVERVIEW, *BOARD_CHOICES]
    ]

    overview = layout_text(view)
    assert overview.startswith("## 🏆 Leaderboards")
    assert "Cash in your wallet" not in overview  # in the menu instead
    assert "💰 **Balance** • P1 **$50** • You: #2" in overview
    assert "No one yet" in overview and "Updated <t:" in overview
    assert not any(isinstance(c, lasting.Press) for c in items(view))  # one page

    await pick(view, "mining_level.0", i := FakeInteraction(FakeUser(7)))
    text = layout_text(view := redrawn(i))
    assert "Top miners" in text and "Level **9**" in text
    assert "-# Level up with /mine" in text
    assert "Page 1/3 • 25 players • You're not ranked • Updated <t:" in text
    await press(view, "Next", i := FakeInteraction(FakeUser(7)))
    assert "Page 2/3" in layout_text(view := redrawn(i))

    await press(view, "Next", other := FakeInteraction(FakeUser(8)))
    assert not other.original_edits  # someone else's screen: refused
    assert read_list_state("nonsense.4") == (OVERVIEW, 0)  # an old or bad id

    await pick(view, f"{OVERVIEW}.0", i := FakeInteraction(FakeUser(7)))
    assert layout_text(view := redrawn(i)).startswith("## 🏆 Leaderboards")
    assert not any(isinstance(c, lasting.Press) for c in items(view))


async def test_stats_view_disables_the_page_on_screen():
    from butterbot.features.stats.views import Page, StatsScreen

    async def build(show):
        return None

    view = StatsScreen(1, FakeUser(), "work", build)
    view.page = Page("Work", "⛏️", "")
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
        heist_steal_page,
        records_page,
        sparkline,
    )

    repo = StatsRepository(db)
    empty = records_page(await repo.records(1), {}, {})
    assert "No games played" in empty.headline and not empty.body

    economy = EconomyRepository(db)
    service = GamblingService(
        GamblingRepository(db, economy), economy, random.Random(3)
    )
    await economy.set_wallet(1, 100_000)
    for _ in range(8):
        await service.play_roll(1, 1_000)
    page = records_page(
        await repo.records(1),
        await repo.game_stats(1),
        await repo.heist_stats(1),
        now=datetime.now(UTC),
    )
    assert page.headline.startswith("**8** games • wagered **$8K**")
    text = layout_text(page.body)
    assert "🏆 Biggest win • " in text and "📉 Biggest loss • " in text
    assert "Favourite • 🎲 Roll • 100% of games" in text
    assert "Last 7 days • **" in text
    assert page.footnote.startswith("Roll, slots, blackjack and heists since <t:")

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

    heist = heist_steal_page(
        await repo.heist_stats(1), await repo.steal_stats(1), "Ripley"
    )
    assert heist.headline == "Heists **–** won • Steals **–** worked"
    rows = layout_text(heist.body).split("```")[1].splitlines()
    assert rows[2].split() == ["Heists", "0", "0", "$0"]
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


async def test_heists_and_steals_shows_tries_against_you(db):
    """A caught thief's try counts as a try against you, not a robbery: one
    success and one failure on the same target read as 2 tries."""
    from datetime import UTC, datetime, timedelta

    from butterbot.features.stats.views import heist_steal_page
    from butterbot.features.steal.repository import StealRepository
    from tests.steal.test_steal import FixedRng

    economy = EconomyRepository(db)
    steals = StealRepository(db, economy)
    for user in (1, 2, 3):
        await economy.set_wallet(user, 500_000)
    start = datetime.now(UTC) - timedelta(hours=8)
    worked = await steals.steal(1, 2, FixedRng(0.0), start)
    caught = await steals.steal(3, 2, FixedRng(0.999), start + timedelta(hours=4))
    assert worked.success and not caught.success
    repo = StatsRepository(db)

    text = layout_text(
        heist_steal_page(
            await repo.heist_stats(2), await repo.steal_stats(2), "Dallas_"
        ).body
    )
    assert "**By Dallas\\_**" in text and "**Steals against Dallas\\_**" in text
    assert "Robbed" not in text and " you" not in text  # others see it too
    assert "🚨 **2 tries** • last <t:" in text
    assert (
        f"Lost {embeds.money_short(worked.amount)} to thieves • got "
        f"{embeds.money_short(caught.amount)} from caught ones"
    ) in text

    nobody = layout_text(
        heist_steal_page(
            await repo.heist_stats(1), await repo.steal_stats(1), "Ripley"
        ).body
    )
    assert "**Steals against Ripley**\n🛡️ Nobody has tried yet" in nobody
