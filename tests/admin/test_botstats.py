"""/bot-stats: the data it collects and its five tabs."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import discord
import pytest

from butterbot.core import embeds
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


def values(items: list) -> str:
    return layout_text(items)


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
    text = values(botstats.data_items(fake_bot(), data))
    assert "Coins" in text and "$1.7K" in text and "1h 0m 0s over 1 outage" in text
    assert "Rows in" not in text and "Messages logged" not in text
    tables = [b for b in text.split("```")[1::2]]
    assert len(tables) == 3
    assert all(len(line) <= 30 for t in tables for line in t.splitlines())


async def test_tabs_build_and_switch():
    bot = fake_bot()
    version = botstats.Version("abc1234", "main", "Merge PR", datetime.now())
    pages = {
        "overview": botstats.overview_items(bot),
        "system": botstats.system_items(bot, version),
        "data": botstats.data_items(bot, botstats.DataStats()),
        "commands": botstats.commands_items(bot, {"info": [1, 2], "valorant": [3]}),
    }
    overview = values(pages["overview"])
    assert "**v1.17.0** • 42 ms ping" in overview
    assert "Up **2h 0m" in overview and "🏆 Largest • Apes • 12" in overview
    assert "Shards" not in overview
    system = values(pages["system"])
    assert "**v1.17.0** • `abc1234` on `main`" in system
    assert not any(gone in system for gone in ("OS", "PID", "Message cache"))
    commands = values(pages["commands"])
    assert "/valorant stats     5  -" in commands
    assert "**1 (14.3%)**" in commands and "By feature" not in commands
    view = botstats.BotStatsView(1, pages)
    view.redraw()
    card, tabs = view.children
    assert [c.label for c in tabs.children] == [
        "Overview", "System", "Data", "Commands", "Jobs"
    ]  # fmt: skip
    assert "## 📊 Butterbot • Overview" in layout_text(view)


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
    assert totals.top == [("ping", 3, 0), ("valorant stats", 2, 1)]
    text = values(botstats.commands_items(fake_bot(), {"info": [1]}, totals))
    assert "▶️ Run • **5** • 7 since start" in text
    assert "❌ Errors • **1 (20.0%)**" in text
    assert "Most used (all time)" in text
    assert "/ping               3  0" in text and "/valorant stats     2  1" in text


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
    assert totals.top == [("bot-stats", 1, 0)]
    assert events


def test_a_branch_under_test_shows_no_version():
    bot = fake_bot()
    bot.version = None  # main.py's released_version() on a test branch
    assert "A branch under test • 42 ms ping" in values(botstats.overview_items(bot))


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
        "Valorant.upgrade_saved_games",
        running=False,
        minutes=2,
        doc="Downloads old games again;\n    stops when done.\n\n    More detail.",
    )
    ranks = fake_loop("Valorant.refresh_ranks", hours=6)
    backup = fake_loop("Backups.nightly", time=[1])
    for loop in (refetch, ranks, backup):
        scheduling._loops[loop.coro.__qualname__] = loop

    @scheduling.keep_running
    async def upgrade_saved_games():
        pass

    @scheduling.keep_running
    async def refresh_ranks():
        raise RuntimeError("API down")

    upgrade_saved_games.__wrapped__.__qualname__ = "Valorant.upgrade_saved_games"
    refresh_ranks.__wrapped__.__qualname__ = "Valorant.refresh_ranks"
    await upgrade_saved_games()
    await refresh_ranks()
    scheduling.note(refetch, "**371 of 371** saved games checked")
    scheduling.activity("Valorant stats loading", "2 screens still downloading games")

    now = datetime(2029, 12, 31, 18, tzinfo=UTC)  # 6 hours before next runs
    text = "\n".join(
        i.content for i in _texts(botstats.jobs_items(fake_bot(), now=now))
    )
    assert "**2** running • 1 stopped • ⚠️ **1** failed" in text
    table = text[text.index("```") : text.rindex("```")]
    lines = [line.rstrip() for line in table.splitlines()[1:]]
    assert lines[0].startswith("Job")
    assert [line.split()[0] for line in lines[1:]] == [
        "Backups", "Nightly", "Valorant", "\x1b[31m!Refresh", "Upgrade",
    ]  # fmt: skip
    assert lines[2].split()[-2:] == ["1d", "6h"]
    assert lines[5].split()[-2:] == ["2m", "done"]
    assert all(len(line) <= embeds.TABLE_WIDTH for line in lines if "\x1b" not in line)
    assert (
        "**Valorant • Upgrade saved games** • **371 of 371** saved games checked"
        in text
    )
    assert "⏳ **Valorant stats loading** • 2 screens still downloading games" in text
    assert "Downloads old games again" not in text  # only once picked

    picked = botstats.jobs_items(fake_bot(), "Valorant • Refresh ranks", now=now)
    details = _texts(picked)[-1].content
    assert details.startswith("**⚠️ Valorant • Refresh ranks**")
    assert "Every 6 h • last run **failed** <t:" in details and "next <t:" in details
    done = botstats.job_details(scheduling.jobs()[2])
    assert done.splitlines()[1] == "Downloads old games again; stops when done."
    assert "• finished" in done and done.endswith("**371 of 371** saved games checked")

    view = botstats.BotStatsView(1, {}, bot=fake_bot())
    view.tab = "jobs"
    view.redraw()
    menu = next(i for i in view.walk_children() if isinstance(i, discord.ui.Select))
    assert [o.label for o in menu.options] == [
        "Backups • Nightly", "Valorant • Refresh ranks", "Valorant • Upgrade saved games",
    ]  # fmt: skip
    scheduling.activity("Valorant stats loading", None)
    scheduling.note(refetch, None)
    assert scheduling.activities() == {} and scheduling.jobs()[2].note is None


def test_no_jobs_running(no_jobs):
    (item,) = botstats.jobs_items(fake_bot())
    assert item.content.endswith("No scheduled jobs are running.")


def test_spans_are_short():
    assert [botstats.span(s) for s in (5, 300, 21600, 172800)] == [
        "5s", "5m", "6h", "2d",
    ]  # fmt: skip


def _texts(items) -> list:
    """The text displays among the items, sections' texts included."""
    found = []
    for item in items:
        if isinstance(item, discord.ui.Section):
            found += [c for c in item.children if isinstance(c, discord.ui.TextDisplay)]
        elif isinstance(item, discord.ui.TextDisplay):
            found.append(item)
    return found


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


async def test_bot_stats_greys_out_after_its_timer():
    """Live numbers: an old panel mustn't be read as current."""
    view = botstats.BotStatsView(1, {"overview": botstats.overview_items(fake_bot())})
    assert view.timeout == botstats.STATS_TIMEOUT == 900
