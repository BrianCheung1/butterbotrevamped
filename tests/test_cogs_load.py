"""Every cog loads against a fresh database, without connecting to Discord.

The command lists below are the bot's public surface. A refactor that moves code
around must keep them the same; change them only when a command is meant to be
added, renamed or removed.
"""

import discord

from main import MyBot

GLOBAL_COMMANDS = {
    "balance", "bank-balance", "blackjack", "bot-stats", "channel-remove",
    "channel-set", "channels-list", "daily", "delete-emote", "deposit", "equip",
    "fish", "give", "heist", "help", "invite", "leaderboard", "mine", "movie-add",
    "movie-list", "movie-remove", "mute", "osrs-decant", "osrs-flips", "osrs-price",
    "patchnote-view", "ping", "reminder", "reminder-delete", "reminder-list", "roll",
    "shop", "slots", "stats", "steal", "steal-emote", "steal-status",
    "steam-game-info", "unmute", "valorant-leaderboard", "valorant-mmr",
    "valorant-stats", "withdraw",
}  # fmt: skip

# Owner and moderator commands, registered only in the development server.
DEV_COMMANDS = {
    "load", "unload", "reload", "reload_dev", "shutdown", "sync", "unsync",
    "set-balance", "steam-add-game", "steam-update-game", "patchnote-add",
    "patchnote-delete", "patchnote-edit", "valorant-remove", "valorant-bulk-remove",
}  # fmt: skip


async def test_every_cog_loads_with_every_command(tmp_path):
    bot = MyBot(db_path=str(tmp_path / "test.db"))
    try:
        await bot.setup_hook()
        assert bot.failed_cogs == []
        assert {c.qualified_name for c in bot.tree.get_commands()} == GLOBAL_COMMANDS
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
        assert {c.qualified_name for c in bot.tree.get_commands()} == GLOBAL_COMMANDS
    finally:
        for name in list(bot.extensions):
            await bot.unload_extension(name)
        await bot.close()
