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
        assert {"help", "ping", "invite", "bot-stats"} <= names["info"]
        assert {"channel set", "channel list"} <= names["channels"]
        assert "mute" in names["moderation"]
        assert "emote steal" in names["emotes"]
        assert list(groups)[0] == "economy"
    finally:
        for name in list(bot.extensions):
            await bot.unload_extension(name)
        await bot.close()
