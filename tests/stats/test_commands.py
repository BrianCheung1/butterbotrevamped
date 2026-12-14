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
    assert reply["embed"].author.name == "Alice"
    view = reply["view"]
    for label in ["Records", "Heists & steals", "Lottery", "Work", "Games"]:
        await press(view, label, p := FakeInteraction(ALICE))
        assert p.edits, label
        flipped = next(c for c in view.children if c.label == label)
        assert flipped.disabled


async def test_stats_can_open_on_another_page_for_someone_else(bot):
    stats = Stats(bot)
    page = discord.app_commands.Choice(name="Work", value="work")
    await stats.stats.callback(stats, i := FakeInteraction(ALICE), BOB, page)
    view = i.sent[0]["view"]
    assert i.sent[0]["embed"].author.name == "Bob"
    assert next(c for c in view.children if c.label == "Work").disabled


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
    assert reply["embed"].title == "🏆 Leaderboards"
    balance = next(f for f in reply["embed"].fields if "Balance" in f.name)
    assert "Bob" in balance.value and "10,000" not in balance.value


async def test_one_board_can_be_opened_directly(bot):
    await rich(bot, u1=500, u2=900)
    boards = Leaderboard(bot)
    i = FakeInteraction(ALICE)
    i.guild = FakeGuild(ALICE, BOB)
    board = discord.app_commands.Choice(name="Balance", value="balance")
    await boards.leaderboard.callback(boards, i, board)
    text = i.followups[0]["embed"].description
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
    assert post["embed"].title == "🏆 Leaderboards" and post["view"].timeout == 86400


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
