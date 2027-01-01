"""/stats, /leaderboard and the daily leaderboard post, run through the cogs."""

import discord
import pytest

from butterbot.features.stats.cog import Leaderboard, Stats, human_ids
from tests.fakes import (
    FakeBot,
    FakeChannel,
    FakeGuild,
    FakeInteraction,
    FakeUser,
    http_error,
    items,
    layout_text,
    press,
)

ALICE, BOB = FakeUser(1, "Alice"), FakeUser(2, "Bob")
ROBOT = FakeUser(3, "Robot")
ROBOT.bot = True


@pytest.fixture
def bot(db):
    return FakeBot(db)


async def rich(bot, **wallets) -> None:
    for user_id, amount in wallets.items():
        await bot.economy.repo.set_wallet(int(user_id[1:]), amount)


async def test_stats_opens_on_games_and_flips_through_every_tab(bot):
    stats = Stats(bot)
    await stats.stats.callback(stats, i := FakeInteraction(ALICE), None, None)
    [reply] = i.sent
    view = reply["view"]
    assert layout_text(view).startswith("## 🎲 Alice\n-# Games\n")
    for label in ["Records", "Heists & steals", "Lottery", "Work", "Games"]:
        await press(view, label, p := FakeInteraction(ALICE))
        assert p.edits, label
        flipped = next(c for c in items(view) if getattr(c, "label", 0) == label)
        assert flipped.disabled


async def test_stats_can_open_on_another_page_for_someone_else(bot):
    stats = Stats(bot)
    page = discord.app_commands.Choice(name="Work", value="work")
    await stats.stats.callback(stats, i := FakeInteraction(ALICE), BOB, page)
    view = i.sent[0]["view"]
    assert layout_text(view).startswith("## ⛏️ Bob\n-# Work\n")
    assert next(c for c in items(view) if getattr(c, "label", 0) == "Work").disabled


async def test_someone_elses_heists_and_steals_name_them_not_you(bot):
    stats = Stats(bot)
    page = discord.app_commands.Choice(name="Heists & steals", value="heist")
    await stats.stats.callback(stats, i := FakeInteraction(ALICE), BOB, page)
    text = layout_text(i.sent[0]["view"])
    assert "**By Bob**" in text and "**Steals against Bob**" in text
    assert " you" not in text and "Your" not in text


def test_human_ids_leaves_out_bots():
    assert human_ids(None) is None
    assert human_ids(FakeGuild(ALICE, BOB, ROBOT)) == {1, 2}


async def test_the_leaderboard_overview_ranks_the_servers_members(bot):
    await rich(bot, u1=500, u2=900, u7=10_000)
    boards = Leaderboard(bot)
    i = FakeInteraction(ALICE)
    i.guild = FakeGuild(ALICE, BOB)
    await boards.leaderboard.callback(boards, i, None)
    assert i.deferred
    [reply] = i.followups
    text = layout_text(reply["view"])
    assert text.startswith("## 🏆 Leaderboards") and "Updated <t:" in text
    balance = text.split("💰 **Balance**")[1].split("\n")[0]
    assert "Bob" in balance and "10,000" not in balance


async def test_one_board_can_be_opened_directly(bot):
    await rich(bot, u1=500, u2=900)
    boards = Leaderboard(bot)
    i = FakeInteraction(ALICE)
    i.guild = FakeGuild(ALICE, BOB)
    board = discord.app_commands.Choice(name="Balance", value="balance")
    await boards.leaderboard.callback(boards, i, board)
    text = layout_text(i.followups[0]["view"])
    assert text.index("Bob") < text.index("Alice")


class Server(FakeGuild):
    def __init__(self, guild_id: int, channel: FakeChannel | None) -> None:
        super().__init__(ALICE, BOB, guild_id=guild_id)
        self.channel = channel

    def get_channel(self, channel_id):
        return self.channel if self.channel and self.channel.id == channel_id else None


async def test_the_daily_post_goes_to_each_server_that_set_a_channel(bot):
    await rich(bot, u1=500)
    posted, broken = FakeChannel(10), FakeChannel(20, fail=http_error())
    bot.guilds = [Server(3, broken), Server(2, None), Server(1, posted)]
    for guild_id, channel_id in [(1, 10), (3, 20)]:
        await bot.channels.repo.set(
            guild_id, "leaderboard_announcements_channel_id", channel_id
        )
    boards = Leaderboard(bot)
    await boards.daily_post.coro(boards)
    [post] = posted.sent  # after a server whose channel refused it
    assert broken.sent == []
    assert "embed" not in post  # a V2 card
    assert layout_text(post["view"]).startswith("## 🏆 Leaderboards")
    assert post["view"].timeout is None
    [menu] = lasting(post["view"])  # the overview has one page: just the menu
    assert menu.custom_id == "lc:server_board"


async def test_the_daily_post_skips_a_server_that_turned_it_off(bot):
    await rich(bot, u1=500)
    channel = FakeChannel(10)
    bot.guilds = [Server(1, channel)]
    await bot.channels.repo.set(1, "leaderboard_announcements_channel_id", 10)
    await bot.channels.set_events(
        1, "leaderboard_announcements_channel_id", frozenset({"lottery"})
    )
    boards = Leaderboard(bot)
    await boards.daily_post.coro(boards)
    assert channel.sent == []


async def test_the_daily_posts_menu_and_pages_keep_working_after_a_restart(bot):
    users = [FakeUser(10 + n, f"P{n}") for n in range(12)]
    for n, user in enumerate(users):
        await bot.economy.repo.set_wallet(user.id, 1_000 * (n + 1))
    guild = FakeGuild(*users, guild_id=1)
    boards = Leaderboard(bot)
    await boards.cog_load()  # registers the board's lasting buttons, as at startup
    [menu] = lasting(await boards._lasting_page(guild, "overview", 0))

    # Anyone picks a board from the post's menu: it opens on page 1, and an
    # old embed post becomes the card.
    i = FakeInteraction(FakeUser(99), values=["balance"])
    i.guild = guild
    await menu.callback(i)
    shown = i.original_edits[-1]
    assert shown["embed"] is None and shown["content"] is None
    assert "🥇 P11" in layout_text(shown["view"])
    menu, previous, following = lasting(shown["view"])
    assert [o.value for o in menu.item.options if o.default] == ["balance"]
    assert previous.item.disabled and not following.item.disabled

    i = FakeInteraction(FakeUser(98))
    i.guild = guild
    await following.callback(i)
    assert "Page 2/2" in layout_text(i.original_edits[-1]["view"])

    # A page past the end (the board shrank) shows the last one.
    page = await boards._lasting_page(guild, "balance", 9)
    assert "Page 2/2" in layout_text(page)
    page = await boards._lasting_page(guild, "made_up", 0)
    assert layout_text(page).startswith("## 🏆 Leaderboards")


async def test_the_notifications_example_shows_todays_boards(bot):
    from butterbot.features.channels.examples import example_posts

    await rich(bot, u1=500)
    boards = Leaderboard(bot)
    bot.get_cog = lambda name: boards if name == "Leaderboard" else None
    found = await example_posts(
        "leaderboard_announcements_channel_id", bot, FakeGuild(ALICE, BOB)
    )
    text = layout_text(found[0])
    assert "Leaderboards" in text and "Alice" in text  # today's richest wallet
    assert "-# 📋 Example Daily leaderboards notification" in text


def lasting(view) -> list:
    """A post's lasting menu and Previous/Next, wherever they sit."""
    return [c for c in items(view) if isinstance(c, discord.ui.DynamicItem)]


def test_the_gambling_board_says_when_nobody_is_up():
    from butterbot.features.stats.views import NOBODY_UP, lasting_board

    down = [{"user_id": 1, "profit": -6_000}, {"user_id": 2, "profit": -80_000}]
    board = layout_text(
        lasting_board("gambling_profit", {"gambling_profit": down}, None, 0)
    )
    assert NOBODY_UP in board
    overview = layout_text(
        lasting_board("overview", {"gambling_profit": down}, None, 0)
    )
    gambling = overview.split("Gambling profit**")[1].split("\n\n")[0]
    assert NOBODY_UP in gambling and "🥇" not in gambling

    up = [{"user_id": 1, "profit": 500}, *down]
    board = layout_text(
        lasting_board("gambling_profit", {"gambling_profit": up}, None, 0)
    )
    assert NOBODY_UP not in board


async def test_stats_refuses_a_bot(bot):
    stats = Stats(bot)
    await stats.stats.callback(stats, i := FakeInteraction(ALICE), ROBOT, None)
    [refusal] = i.sent
    assert refusal["ephemeral"] and "Bots don't have stats" in (
        refusal["embed"].description
    )


async def test_a_slow_tab_never_shows_under_another_tab(bot):
    """Two quick clicks: the first one's page loads last. The tab that's lit
    always matches the page shown."""
    import asyncio

    stats = Stats(bot)
    await stats.stats.callback(stats, i := FakeInteraction(ALICE), None, None)
    view = i.sent[0]["view"]
    build, gate = view.build, asyncio.Event()

    async def slow_records(tab):
        if tab == "records":
            await gate.wait()
        return await build(tab)

    view.build = slow_records
    first = asyncio.create_task(press(view, "Records", FakeInteraction(ALICE)))
    await asyncio.sleep(0)
    await press(view, "Work", FakeInteraction(ALICE))
    gate.set()
    await first
    lit = next(c for c in items(view) if getattr(c, "disabled", False))
    assert lit.label == "Records" and "Records" in layout_text(view)


async def test_a_new_player_gets_a_starting_point(bot):
    stats = Stats(bot)
    await stats.stats.callback(stats, i := FakeInteraction(ALICE), None, None)
    text = layout_text(i.sent[0]["view"])
    assert "No games played yet." in text and "**New here?**" in text


async def test_right_click_menus_open_stats_and_the_profile(bot):
    stats = Stats(bot)
    await stats.stats_menu(i := FakeInteraction(ALICE), BOB)
    assert layout_text(i.sent[0]["view"]).startswith("## 🎲 Bob\n-# Games\n")
    await stats.profile_menu(p := FakeInteraction(ALICE), BOB)
    assert p.deferred and p.followups  # the same public card as /profile


async def test_right_click_valorant_stats_on_someone_unlinked_says_so(bot):
    stats = Stats(bot)
    await stats.valorant_menu(i := FakeInteraction(ALICE), BOB)
    [refusal] = i.sent
    assert (
        refusal["ephemeral"] and "**Bob** hasn't linked" in refusal["embed"].description
    )
