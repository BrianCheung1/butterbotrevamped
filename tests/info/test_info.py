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


async def test_help_marks_mod_only_and_permission_commands(tmp_path):
    from butterbot.features.info.help import (
        MOD_NOTE,
        category_embed,
        overview_embed,
        restriction,
    )

    bot = MyBot(db_path=str(tmp_path / "t.db"))
    try:
        await bot.setup_hook()
        groups = command_groups(bot.tree)
        tags = {c.qualified_name: restriction(c) for v in groups.values() for c in v}
        assert {n for n, t in tags.items() if t == "🛡️ Mods only"} == {
            "mute",
            "unmute",
            "notifications",
        }
        assert tags["emote delete"] == "🔒 Needs Manage Emojis"
        assert tags["movie remove"] == "🛡️ Mods or whoever added it"
        assert tags["emote copy"] is None and tags["daily"] is None

        page = category_embed("moderation", groups["moderation"])
        assert "**`/mute <member> [duration] [reason]`** • 🛡️ Mods only" in (
            page.description
        )
        assert MOD_NOTE in page.footer.text
        economy = category_embed("economy", groups["economy"])
        assert "Mods only" not in economy.description + economy.footer.text

        fields = {f.name: f.value for f in overview_embed(groups).fields}
        assert fields["🔇 Moderation"].endswith("• 🛡️ mods only")
        assert "mods" not in fields["💰 Economy"]
    finally:
        for name in list(bot.extensions):
            await bot.unload_extension(name)
        await bot.close()
