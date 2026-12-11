"""/profile: one card with account info, money, work levels, leaderboard
placings, titles and roles."""

from datetime import UTC, datetime

import discord

from butterbot.core.embeds import Color
from butterbot.features.economy import titles
from butterbot.features.stats.cog import Stats
from butterbot.features.stats.profile import MAX_ROLES, placings
from butterbot.features.work.rules import level_progress, next_level_xp, xp_for_level
from tests.fakes import FakeBot, FakeGuild, FakeInteraction, FakeUser, set_stat


class Role:
    def __init__(self, name: str, default: bool = False) -> None:
        self.name, self.mention, self.default = name, f"<@&{name}>", default

    def is_default(self) -> bool:
        return self.default


def member(user_id=1, name="Ripley", roles=("Crew", "Captain")):
    person = FakeUser(user_id, name)
    person.created_at = datetime(2020, 5, 1, tzinfo=UTC)
    person.joined_at = datetime(2025, 3, 1, tzinfo=UTC)
    person.premium_since = None
    person.color = discord.Color.red()
    # Lowest first, @everyone at the bottom, as discord.py gives them.
    person.roles = [Role("everyone", default=True), *map(Role, roles)]
    return person


async def profile(bot, viewer, user=None, guild=None) -> discord.Embed:
    """Run /profile in `guild` (one the bot is in), or outside a server."""
    if guild is not None:
        bot.guilds.append(guild)
    reply = await run(bot, viewer, user, guild)
    assert not reply.get("ephemeral")
    return reply["embed"]


async def run(bot, viewer, user=None, guild=None) -> dict:
    stats = Stats(bot)
    i = FakeInteraction(viewer)
    i.guild = guild
    await stats.profile.callback(stats, i, user)
    [reply] = i.sent or i.followups
    return reply


def fields(embed: discord.Embed) -> dict[str, str]:
    return {f.name: f.value for f in embed.fields}


async def test_a_full_profile_in_a_server(db):
    bot = FakeBot(db)
    ripley, bob = member(), member(2, "Bob", roles=())
    await bot.economy.repo.set_wallet(1, 2_550_000)
    await bot.economy.repo.set_wallet(2, 90_000)
    await set_stat(db, 1, "mining_level", 12)
    await bot.economy.repo.buy_title(1, "big_shot", 1_000_000)

    embed = await profile(bot, ripley, guild=FakeGuild(ripley, bob))
    assert embed.title == "👤 Ripley • 🥈 Big Shot"
    assert embed.color == discord.Color.red()
    assert "Joined Discord <t:" in embed.description
    assert "Joined this server <t:" in embed.description
    shown = fields(embed)
    assert "Wallet **$1,550,000**" in shown["💰 Money"]
    assert "⛏️ Mining **Level 12**" in shown["⚒️ Work"]
    assert shown["🏆 Leaderboards"].startswith("🥇 Balance — **$1,550,000**")
    assert "🥇 Mining level" in shown["🏆 Leaderboards"]
    owns = f"Owns 1/{len(titles.TITLES)}: 🥈"
    assert shown["🏷️ Titles"] == f"Showing **🥈 Big Shot**\n{owns}"
    assert shown["🎭 Roles (2)"] == "<@&Captain> <@&Crew>"  # highest first


async def test_someone_new_outside_a_server(db):
    bot = FakeBot(db)
    stranger = FakeUser(5, "Newbie")
    stranger.created_at = datetime(2024, 1, 1, tzinfo=UTC)
    embed = await profile(bot, FakeUser(1), stranger)
    assert embed.title == "👤 Newbie"
    assert "this server" not in embed.description
    shown = fields(embed)
    assert shown["🏆 Leaderboards"].startswith("Not in a top 10 yet")
    assert shown["🏷️ Titles"].startswith("None yet")
    assert shown["🔥 Daily streak"] == "**0** day(s)"
    assert not any(name.startswith("🎭") for name in shown)


async def test_placings_outside_a_server_say_so(db):
    bot = FakeBot(db)
    await bot.economy.repo.set_wallet(1, 500)
    embed = await profile(bot, FakeUser(1))
    assert "Across every server" in fields(embed)["🏆 Leaderboards"]


def test_placings_keep_only_the_top_ten_best_first():
    row = lambda uid: {"user_id": uid}  # noqa: E731
    boards = {
        "balance": [row(u) for u in range(2, 14)] + [row(1)],  # 13th
        "mining_level": [row(2), row(3), row(1)],  # 3rd
        "biggest_win": [row(1)],  # 1st
    }
    assert [(k, r) for k, r, _ in placings(boards, 1)] == [
        ("biggest_win", 1),
        ("mining_level", 3),
    ]


async def test_a_long_role_list_is_cut_short(db):
    many = member(roles=[f"r{n}" for n in range(MAX_ROLES + 5)])
    embed = await profile(FakeBot(db), many, guild=FakeGuild(many))
    roles = fields(embed)[f"🎭 Roles ({MAX_ROLES + 5})"]
    assert roles.endswith("+5 more") and roles.count("<@&") == MAX_ROLES


async def test_the_default_color_falls_back_to_the_bots(db):
    plain = member()
    plain.color = discord.Color.default()
    embed = await profile(FakeBot(db), plain, guild=FakeGuild(plain))
    assert embed.color == Color.INFO


async def test_bots_have_no_profile(db):
    robot = FakeUser(7, "Robot")
    robot.bot = True
    reply = await run(FakeBot(db), FakeUser(1), robot)
    assert reply["ephemeral"]
    assert "Bots don't have profiles" in reply["embed"].description


async def test_a_server_the_bot_isnt_in_ranks_against_everyone(db):
    """A user-installed /profile in someone else's server: its members aren't
    known there, so it ranks against everyone, not against nobody."""
    bot = FakeBot(db)
    await bot.economy.repo.set_wallet(1, 500)
    reply = await run(bot, member(), guild=FakeGuild(guild_id=77))
    shown = fields(reply["embed"])
    assert shown["🏆 Leaderboards"].startswith("🥇 Balance")
    assert "Across every server" in shown["🏆 Leaderboards"]
    assert "/leaderboard" not in reply["embed"].footer.text


def test_the_level_bar_starts_where_the_level_started():
    start, end = xp_for_level(12), next_level_xp(12)
    assert level_progress(12, start) == (0, end - start)
    assert level_progress(12, end - 1) == (end - start - 1, end - start)
