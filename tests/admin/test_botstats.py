"""/bot-stats: the data it collects and its five tabs."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import discord
import pytest

from butterbot.features.admin import botstats, repository
from tests.fakes import layout_text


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
    assert "Uptime: 2h 0m" in values(pages["overview"])
    view = botstats.BotStatsView(1, pages)
    view.redraw()
    card, tabs = view.children
    assert [c.label for c in tabs.children] == [
        "Overview", "System", "Data", "Commands", "Jobs"
    ]  # fmt: skip
    assert view.embed() is pages["overview"]
    text = layout_text(view)
    assert "**🏓 Ping** 42 ms\n**⏱️ Uptime** 2h 0m" in text  # a line each, not boxes


async def test_all_time_command_counts(db):
    from butterbot.features.admin.repository import CommandUsageRepository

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
    from butterbot.features.admin.repository import CommandUsageRepository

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


# ---------------- Jobs ----------------


@pytest.fixture
def no_jobs(monkeypatch):
    from butterbot.core import scheduling

    for name in ("_runs", "_notes", "_loops", "_activities"):
        monkeypatch.setattr(scheduling, name, {})
    return scheduling


def fake_loop(qualname, running=True, hours=None, minutes=None, time=(), doc=""):
    coro = SimpleNamespace(__qualname__=qualname, __doc__=doc)
    return SimpleNamespace(
        coro=coro,
        time=list(time),
        hours=hours,
        minutes=minutes,
        seconds=None,
        is_running=lambda: running,
        next_iteration=datetime(2030, 1, 1, tzinfo=UTC) if running else None,
    )


async def test_jobs_tab_shows_each_job_and_its_progress(no_jobs):
    scheduling = no_jobs
    refetch = fake_loop(
        "Valorant.refetch_games",
        running=False,
        minutes=2,
        doc="Downloads old games again;\n    stops when done.\n\n    More detail.",
    )
    ranks = fake_loop("Valorant.refresh_ranks", hours=6)
    backup = fake_loop("Backups.nightly", time=[1])
    for loop in (refetch, ranks, backup):
        scheduling._loops[loop.coro.__qualname__] = loop

    @scheduling.keep_running
    async def refetch_games():
        pass

    @scheduling.keep_running
    async def refresh_ranks():
        raise RuntimeError("API down")

    refetch_games.__wrapped__.__qualname__ = "Valorant.refetch_games"
    refresh_ranks.__wrapped__.__qualname__ = "Valorant.refresh_ranks"
    await refetch_games()
    await refresh_ranks()
    scheduling.note(refetch, "**371 of 371** saved games checked")
    scheduling.activity("Valorant stats loading", "2 screens still downloading games")

    embed = botstats.jobs_embed(fake_bot())
    fields = {f.name: f.value for f in embed.fields}
    assert list(fields)[:3] == [
        "🟢 Backups • Nightly",
        "✅ Valorant • Refetch games",
        "⚠️ Valorant • Refresh ranks",
    ]
    assert fields["🟢 Backups • Nightly"].startswith(
        "Daily • hasn't run yet • next <t:"
    )
    done = fields["✅ Valorant • Refetch games"]
    assert done.startswith(
        "-# Downloads old games again; stops when done.\nEvery 2 min"
    )
    assert "last ran <t:" in done and "• finished" in done and "detail" not in done
    assert done.endswith("\n**371 of 371** saved games checked")
    failed = fields["⚠️ Valorant • Refresh ranks"]
    assert "Every 6 h • last run **failed** <t:" in failed and "next <t:" in failed
    assert fields["⏳ Other background work"] == (
        "**Valorant stats loading** • 2 screens still downloading games"
    )
    scheduling.activity("Valorant stats loading", None)
    scheduling.note(refetch, None)
    assert scheduling.activities() == {} and scheduling.jobs()[1].note is None


def test_no_jobs_running(no_jobs):
    assert (
        botstats.jobs_embed(fake_bot()).description == "No scheduled jobs are running."
    )


async def test_bot_stats_has_a_tab_for_each_page(db):
    from butterbot.features.admin.cog import Admin
    from tests.fakes import FakeBot, FakeInteraction, items, press

    admin = Admin(bot := FakeBot(db))
    bot.tree = SimpleNamespace(walk_commands=lambda: iter(admin.walk_app_commands()))
    bot.user.created_at = datetime(2024, 1, 1, tzinfo=UTC)
    bot.start_time = datetime(2026, 1, 1, tzinfo=UTC)
    bot.latency, bot.shard_count = 0.042, None
    bot.users, bot.emojis, bot.voice_clients = [], [], []
    bot.cogs, bot.get_cog = {"Admin": admin}, lambda name: None
    await admin.stats.callback(admin, i := FakeInteraction())
    [reply] = i.followups
    view = reply["view"]
    assert "Overview" in layout_text(view).split("\n")[0]
    tabs = [b.label for b in items(view) if isinstance(b, discord.ui.Button)]
    tabs = [label for label in tabs if label not in ("Overview", "Refresh")]
    assert tabs
    for label in tabs:
        await press(view, label, p := FakeInteraction())
        assert p.edits, label

    # Refresh builds every page again (uptime and jobs go stale).
    old = view.pages
    await press(view, "Refresh", r := FakeInteraction())
    assert r.deferred and view.pages is not old
