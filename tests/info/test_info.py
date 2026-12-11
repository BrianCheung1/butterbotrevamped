from datetime import timedelta

from butterbot.features.info.cog import command_groups, format_uptime
from main import MyBot


def test_format_uptime():
    assert format_uptime(timedelta(seconds=5)) == "5s"
    assert format_uptime(timedelta(days=1, seconds=61)) == "1d 0h 1m 1s"


async def test_help_groups_by_feature(tmp_path):
    bot = MyBot(db_path=str(tmp_path / "t.db"))
    try:
        await bot.setup_hook()
        groups = command_groups(bot.tree)
        names = {k: {c.qualified_name for c in v} for k, v in groups.items()}
        assert {"help", "ping", "invite"} <= names["info"]
        assert "bot-stats" not in names["info"]  # an owner tool, not in /help
        assert names["channels"] == {"notifications"}
        assert "mute" in names["moderation"]
        assert "emote copy" in names["emotes"]
        assert list(groups)[0] == "economy"
    finally:
        for name in list(bot.extensions):
            await bot.unload_extension(name)
        await bot.close()
