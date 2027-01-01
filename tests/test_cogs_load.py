"""Every cog loads against a fresh database, without connecting to Discord.

The command lists below are the bot's public surface. A refactor that moves code
around must keep them the same; change them only when a command is meant to be
added, renamed or removed.
"""

import discord
from discord import app_commands

from main import MyBot

GLOBAL_COMMANDS = {
    "balance",
    "bank",
    "bet start",
    "bet list",
    "blackjack",
    "daily",
    "emote delete",
    "emote copy",
    "equip",
    "fish",
    "give",
    "heist",
    "help",
    "invite",
    "leaderboard",
    "link",
    "lottery",
    "mine",
    "movies",
    "music",
    "mute",
    "settings notifications",
    "patchnotes",
    "ping",
    "play",
    "profile",
    "roll",
    "shop",
    "slots",
    "stats",
    "steal",
    "unmute",
    "valorant leaderboard",
    "valorant mmr",
    "valorant stats",
    "tft leaderboard",
    "tft stats",
}  # fmt: skip

# Registered only in the development server: owner tools (owner_command),
# plus the Valorant and TFT clean-up commands that moderators can use too.
OWNER_COMMANDS = {
    "reload", "sync", "error-test", "restart", "backup", "bot-stats",
    "player", "welcome",
}  # fmt: skip
MOD_COMMANDS = {"valorant-remove", "tft-remove"}
DEV_COMMANDS = OWNER_COMMANDS | MOD_COMMANDS


async def test_every_cog_loads_with_every_command(tmp_path):
    bot = MyBot(db_path=str(tmp_path / "test.db"))
    try:
        await bot.setup_hook()
        assert bot.failed_cogs == []
        assert {
            c.qualified_name
            for c in bot.tree.walk_commands()
            if not isinstance(c, app_commands.Group)
        } == GLOBAL_COMMANDS
        menus = {
            c.name for c in bot.tree.get_commands(type=discord.AppCommandType.user)
        }
        assert menus == {
            "View profile",
            "Stats",
            "Valorant stats",
            "Give money",
            "Mute",
        }  # at most 5
        on_messages = {
            c.name for c in bot.tree.get_commands(type=discord.AppCommandType.message)
        }
        assert on_messages == {"Copy emoji"}
        dev_guild = discord.Object(1)  # DEV_GUILD_ID in conftest
        dev = {c.qualified_name for c in bot.tree.get_commands(guild=dev_guild)}
        assert dev == DEV_COMMANDS
    finally:
        # Unloading runs each cog's cog_unload, which stops its background loops.
        for name in list(bot.extensions):
            await bot.unload_extension(name)
        await bot.close()


async def test_reload_all_reloads_every_cog(tmp_path):
    """What /reload does with no cog name: every cog, old folders and features."""
    from butterbot.core.extensions import discover

    bot = MyBot(db_path=str(tmp_path / "test.db"))
    try:
        await bot.setup_hook()
        names = discover()
        assert "butterbot.features.economy.cog" in names
        assert "butterbot.features.gambling.cog" in names
        for name in names:
            if name in bot.extensions:
                await bot.reload_extension(name)
        assert {
            c.qualified_name
            for c in bot.tree.walk_commands()
            if not isinstance(c, app_commands.Group)
        } == GLOBAL_COMMANDS
    finally:
        for name in list(bot.extensions):
            await bot.unload_extension(name)
        await bot.close()


async def test_settings_is_hidden_from_members_who_cant_time_out(tmp_path):
    """Discord sets who sees a command on the group, never a subcommand."""
    bot = MyBot(db_path=str(tmp_path / "test.db"))
    try:
        await bot.setup_hook()
        settings = bot.tree.get_command("settings")
        assert settings.guild_only
        assert settings.default_permissions == discord.Permissions(
            moderate_members=True
        )
        assert bot.tree.get_command("movies").guild_only
    finally:
        for name in list(bot.extensions):
            await bot.unload_extension(name)
        await bot.close()


async def test_owner_tools_are_owner_only_and_hidden(tmp_path):
    from butterbot.core.checks import DEV_MOD_TAG, OWNER_TAG, is_owner_check

    bot = MyBot(db_path=str(tmp_path / "test.db"))
    try:
        await bot.setup_hook()
        dev = {c.name: c for c in bot.tree.get_commands(guild=discord.Object(1))}
        for name in OWNER_COMMANDS:
            command = dev[name]
            assert is_owner_check in command.checks, name
            assert command.default_permissions.administrator, name
            assert (
                command.default_permissions.value
                == discord.Permissions(administrator=True).value
            ), name
            assert command.description.startswith(OWNER_TAG), name  # in the list
            assert len(command.description) <= 100, name  # Discord's limit
        for name in MOD_COMMANDS:
            assert is_owner_check not in dev[name].checks
            assert dev[name].description.startswith(DEV_MOD_TAG), name
    finally:
        await bot.close()


def test_nothing_the_bot_posts_pings(tmp_path):
    """Mentions in V2 card text ping like message content: the bot turns
    every ping off (a mention still shows as a name)."""
    bot = MyBot(db_path=str(tmp_path / "test.db"))
    mentions = bot.allowed_mentions
    assert not (mentions.everyone or mentions.users or mentions.roles)
    assert not mentions.replied_user
