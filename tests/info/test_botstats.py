"""/bot-stats: the data it collects and its four tabs."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import discord

from butterbot.features.info import botstats, repository


def fake_bot():
    guild = SimpleNamespace(
        name="Apes", member_count=12, text_channels=[1, 2], voice_channels=[3]
    )
    user = SimpleNamespace(
        display_name="ButterBot",
        display_avatar=SimpleNamespace(url="https://cdn.example/a.png"),
        created_at=datetime(2020, 1, 1).astimezone(),
    )
    return SimpleNamespace(
        user=user,
        guilds=[guild],
        users=[1, 2, 3],
        emojis=[1],
        shard_count=None,
        latency=0.042,
        start_time=datetime.now(UTC) - timedelta(hours=2),
        cached_messages=[1, 2],
        voice_clients=[],
        cogs={"Info": 1, "Valorant": 2},
        failed_cogs=[],
        command_uses=Counter({"valorant stats": 5, "ping": 2}),
        command_errors=1,
        get_cog=lambda name: None,
        version="1.17.0",
    )


def values(embed: discord.Embed) -> str:
    return "\n".join(f"{f.name}: {f.value}" for f in embed.fields)


def test_size_and_uptime():
    assert botstats.size(512) == "512 B"
    assert botstats.size(1536) == "1.5 KB"
    assert botstats.format_uptime(timedelta(seconds=5)) == "5s"
    assert botstats.format_uptime(timedelta(days=1, seconds=61)) == "1d 0h 1m 1s"


def test_memory_and_cpu_without_extra_packages():
    memory = botstats.memory_used()
    assert memory is not None and memory > 1024 * 1024
    assert botstats.cpu_share() >= 0


async def test_collect_data_counts_every_table(db, tmp_path):
    conn = db.connection
    await conn.execute("INSERT INTO users (user_id, balance) VALUES (1, 500), (2, 250)")
    await conn.execute(
        "INSERT INTO user_bank_stats (user_id, bank_balance) VALUES (1, 1000)"
    )
    await conn.execute(
        "INSERT INTO bot_downtime VALUES ('2026-01-01 00:00:00', '2026-01-01 01:00:00')"
    )
    await conn.commit()
    data = await repository.collect_data(conn, str(tmp_path / "test.db"))
    assert data.accounts == 2 and data.wallets == 750 and data.banks == 1000
    assert data.tables["users"] == 2 and "valorant_games" in data.tables
    assert data.downtime == timedelta(hours=1) and data.downtimes == 1
    assert data.file_size and data.file_size > 0
    embed = botstats.data_embed(fake_bot(), data)
    assert "1,750" in values(embed)
    assert "Rows in" not in values(embed) and "Messages logged" not in values(embed)


async def test_tabs_build_and_switch():
    bot = fake_bot()
    version = botstats.Version("abc1234", "main", "Merge PR", datetime.now())
    pages = {
        "overview": botstats.overview_embed(bot),
        "system": botstats.system_embed(bot, version),
        "data": botstats.data_embed(bot, botstats.DataStats()),
        "commands": botstats.commands_embed(bot, {"info": [1, 2], "valorant": [3]}),
    }
    assert "🔖 Version: v1.17.0" in values(pages["overview"])
    assert all(p.footer.text == "Butterbot v1.17.0" for p in pages.values())
    assert "**v1.17.0** • `abc1234` on `main`" in values(pages["system"])
    assert "42 ms" in values(pages["overview"])
    assert "Apes (12)" in values(pages["overview"])
    system = values(pages["system"])
    assert "`abc1234` on `main`" in system
    assert not any(gone in system for gone in ("OS", "Async tasks", "Message cache"))
    commands = values(pages["commands"])
    assert "`/valorant stats` • 5" in commands and "1 (14.3%)" in commands
    assert "By feature" not in commands
    view = botstats.BotStatsView(1, pages)
    assert [c.label for c in view.children] == [
        "Overview", "System", "Data", "Commands"
    ]  # fmt: skip
    assert view.embed() is pages["overview"]


async def test_all_time_command_counts(db):
    from butterbot.features.info.repository import CommandUsageRepository

    repo = CommandUsageRepository(db)
    for _ in range(3):
        await repo.record_use("ping")
    await repo.record_use("valorant stats")
    await repo.record_use("valorant stats")
    await repo.record_error("valorant stats")
    totals = await repo.totals()
    assert (totals.uses, totals.errors) == (5, 1)
    assert totals.top == [("ping", 3), ("valorant stats", 2)]
    embed = botstats.commands_embed(fake_bot(), {"info": [1]}, totals)
    text = values(embed)
    assert "5 all time" in text and "7 since start" in text
    assert "1 (20.0%) all time" in text
    assert "Most used (all time)" in text and "`/ping` • 3" in text


def test_command_name_includes_subcommands():
    from butterbot.features.admin.events import command_name

    assert command_name({"name": "ping"}) == "ping"
    assert command_name({"name": "valorant", "options": [
        {"type": 1, "name": "stats", "options": [{"type": 3, "name": "name"}]}
    ]}) == "valorant stats"  # fmt: skip
    group = {"type": 2, "name": "a", "options": [{"type": 1, "name": "b"}]}
    assert command_name({"name": "x", "options": [group]}) == "x a b"


async def test_bot_stats_counts_itself(db):
    """The use is counted before the command runs, so /bot-stats includes
    the run that's showing the numbers."""
    from collections import Counter

    from butterbot.features.admin.events import CommandEvents
    from butterbot.features.info.repository import CommandUsageRepository

    bot = SimpleNamespace(
        tree=SimpleNamespace(on_error=None),
        command_uses=Counter(),
        command_errors=0,
        command_usage=CommandUsageRepository(db),
    )
    events = CommandEvents(bot)
    interaction = SimpleNamespace(
        type=discord.InteractionType.application_command,
        data={"name": "bot-stats"},
    )
    assert await bot.tree.interaction_check(interaction) is True
    autocomplete = SimpleNamespace(
        type=discord.InteractionType.autocomplete, data={"name": "bot-stats"}
    )
    await bot.tree.interaction_check(autocomplete)  # not a run
    assert bot.command_uses == Counter({"bot-stats": 1})
    totals = await bot.command_usage.totals()
    assert totals.top == [("bot-stats", 1)]
    assert events


def test_a_branch_under_test_shows_no_version():
    bot = fake_bot()
    bot.version = None  # main.py's released_version() on a test branch
    embed = botstats.overview_embed(bot)
    assert "🔖 Version: –" in values(embed)
    assert not embed.footer.text
