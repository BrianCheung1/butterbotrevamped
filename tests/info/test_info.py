from butterbot.features.info.cog import command_groups
from main import MyBot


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
        HelpLayout,
        category_items,
        overview_items,
        restriction,
    )
    from tests.fakes import layout_text

    def text(items):
        return "\n".join(i.content for i in items if hasattr(i, "content"))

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

        page = text(category_items("moderation", groups["moderation"]))
        assert "**`/mute <member> [duration] [reason]`** • 🛡️ Mods only" in page
        assert MOD_NOTE in page
        economy = text(category_items("economy", groups["economy"]))
        assert "Mods only" not in economy

        overview = text(overview_items(groups, "1.17.0")).split("\n")
        moderation = overview.index(next(x for x in overview if "🔇 Moderation" in x))
        assert overview[moderation + 1] == "-# 2 commands • 🛡️ mods only"
        assert "-# Butterbot v1.17.0 • " in overview[-1]

        view = HelpLayout(1, groups, "1.17.0")  # every page fits Discord's limits
        for key in ["overview", *groups]:
            view.key = key
            view.redraw()
            assert layout_text(view)
    finally:
        for name in list(bot.extensions):
            await bot.unload_extension(name)
        await bot.close()


async def test_ping_shows_the_version(db):
    from butterbot.features.info.cog import Info
    from tests.fakes import FakeBot, FakeInteraction

    bot = FakeBot(db)
    bot.latency = 0.042
    cog = Info(bot)
    await cog.ping.callback(cog, i := FakeInteraction())
    assert "Version: **v1.17.0**" in i.sent[0]["embed"].description
    bot.version = None  # a branch under test
    await cog.ping.callback(cog, i := FakeInteraction())
    assert "Version" not in i.sent[0]["embed"].description
