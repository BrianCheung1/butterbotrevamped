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
        assert names["channels"] == {"settings notifications"}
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
        help_post,
        overview_items,
        restriction,
        section_items,
        sections,
    )
    from tests.fakes import layout_text as text

    bot = MyBot(db_path=str(tmp_path / "t.db"))
    try:
        await bot.setup_hook()
        groups = command_groups(bot.tree)
        tags = {c.qualified_name: restriction(c) for v in groups.values() for c in v}
        assert {n for n, t in tags.items() if t == "🛡️ Mods only"} == {
            "mute",
            "unmute",
            "settings notifications",
        }
        assert tags["emote delete"] == "🔒 Needs Manage Emojis"
        assert tags["emote copy"] is None and tags["daily"] is None

        found = sections(groups)
        assert list(found) == ["economy", "stats", "gaming", "server", "bot"]
        assert found["economy"] == [
            "economy", "work", "gambling", "bets", "heist", "lottery", "steal"
        ]  # fmt: skip
        assert found["gaming"] == ["activity", "valorant", "tft", "riot"]
        assert sorted(f for fs in found.values() for f in fs) == sorted(groups)

        server = text(section_items("server", groups))
        assert "### 🔇 Moderation" in server and "### 🎬 Movies" in server
        mute = next(x for x in server.splitlines() if x.startswith("**`/mute`** — "))
        assert mute.endswith(" • 🛡️ Mods only")
        assert MOD_NOTE in server
        economy = text(section_items("economy", groups))
        assert "/slots" in economy and "/lottery" in economy and "/mine" in economy
        assert "New here? Start with this" not in economy
        assert "Mods only" not in economy
        assert all(len(line) < 120 for line in economy.splitlines())  # a line each

        overview = text(overview_items(groups, "1.17.0")).split("\n")
        at = overview.index(next(x for x in overview if x.startswith("**🏠 Server**")))
        assert overview[at] == "**🏠 Server** — Music, movies, mods and settings"
        sections_lines = [x for x in overview if " — " in x and x.startswith("**")]
        assert len(sections_lines) == 5 and all(len(x) <= 50 for x in sections_lines)
        assert "-# Butterbot v1.17.0 • " in overview[-1]
        assert "New here? Start with this" in overview[1]
        assert len(overview) <= 16

        for key in ["overview", *found]:  # every page fits Discord's limits
            assert text(help_post(1, groups, "1.17.0", key))

        url = "https://discord.com/oauth2/authorize?client_id=5"
        home = help_post(1, groups, "1.17.0", servers=3, invite=url)
        assert "-# Butterbot v1.17.0 • In 3 servers • " in text(home)
        links = [c for c in home.walk_children() if getattr(c, "url", None)]
        assert [(c.label, c.url) for c in links] == [("Add to your server", url)]
        economy_page = help_post(1, groups, "1.17.0", "economy", 3, url)
        assert not any(getattr(c, "url", None) for c in economy_page.walk_children())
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
