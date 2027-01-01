"""The error log: what it forwards, how it reads, restarts vs crashes, and
who sees the option on /notifications."""

import asyncio
import logging
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import aiosqlite
import discord

from butterbot.core import activity
from butterbot.core.activity import Activity
from butterbot.core.crash import save_crash, take_crash
from butterbot.core.migrations import add_missing_columns, columns
from butterbot.core.uptime import LastRun, Uptime
from butterbot.features.admin.events import options_text
from butterbot.features.channels import rules
from butterbot.features.channels.repository import GuildSettingsRepository
from butterbot.features.channels.service import ChannelService
from butterbot.features.errorlog import report
from butterbot.features.errorlog.cog import ErrorLog, ErrorLogHandler
from tests.fakes import FakeChannel

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def record(name="Gambling", level=logging.ERROR, msg="boom", exc=None, **extra):
    exc_info = None
    if exc is not None:
        try:
            raise exc
        except Exception:
            exc_info = sys.exc_info()
    rec = logging.LogRecord(name, level, __file__, 1, msg, None, exc_info)
    rec.__dict__.update(extra)
    return rec


# ---------------- What gets forwarded ----------------


def test_errors_and_connection_warnings_are_forwarded_nothing_else():
    assert report.forwards(record(level=logging.ERROR))
    assert report.forwards(record(name="discord.gateway", level=logging.WARNING))
    assert not report.forwards(record(level=logging.WARNING))
    assert not report.forwards(record(level=logging.INFO))
    # Its own trouble posting is never posted (that would loop).
    assert not report.forwards(record(name=report.OWN_LOGGER))


def lag(at: float):
    rec = record(
        name="discord.gateway",
        level=logging.WARNING,
        msg="Can't keep up, shard ID None websocket is 41.3s behind.",
    )
    rec.created = at
    return rec


def test_a_one_off_lag_warning_stays_quiet():
    lags = report.LagFilter()
    assert not lags.allows(lag(0))
    assert not lags.allows(lag(report.LAG_WINDOW + 1))  # far apart: two one-offs


def test_lag_warnings_close_together_post_once_per_window():
    lags = report.LagFilter()
    allowed = [lags.allows(lag(t)) for t in (0, 60, 120, 300, 700, 1350)]
    # 1350 is over 10 minutes after the last one: a new one-off
    assert allowed == [False, True, False, False, True, False]


def test_other_gateway_warnings_always_post():
    lags = report.LagFilter()
    blocked = record(
        name="discord.gateway", level=logging.WARNING, msg="heartbeat blocked"
    )
    assert lags.allows(blocked) and lags.allows(blocked)


def test_the_handler_skips_a_one_off_lag():
    handler = ErrorLogHandler()
    handler.emit(lag(0))
    assert handler.take() == ([], 0)
    handler.emit(lag(30))
    assert len(handler.take()[0]) == 1


def test_repeats_collapse_into_one_report():
    reports = report.group(
        [record(msg="db locked"), record(msg="db locked"), record(msg="other")]
    )
    assert [r.count for r in reports] == [2, 1]


# ---------------- How it reads ----------------


def test_failed_command_card_says_what_who_where_and_why():
    rec = record(
        name="CommandEvents",
        msg="\x1b[31m[Server] user: ERROR in /roll\x1b[0m",
        exc=KeyError("wallet"),
        command="/roll",
        user="<@7> (tester)",
        where="<#5> in Test server",
        options="amount: 5k",
    )
    embed = report.report_embed(report.Report(rec, count=2))
    assert embed.title == "❌ /roll failed (×2)"
    assert embed.description.startswith("**KeyError: 'wallet'**")
    assert "```py" in embed.description and "Traceback" in embed.description
    fields = {f.name: f.value for f in embed.fields}
    assert fields == {
        "Who": "<@7> (tester)",
        "Where": "<#5> in Test server",
        "Options": "amount: 5k",
    }


def test_an_error_logged_during_a_command_says_who_where_and_what():
    """A feature's own error (the TFT key expired) while someone's command ran:
    the card names the command, the person, the channel and what they typed."""
    doing = Activity("/tft stats", "<@7> (tester)", "<#5> in Test server", "name: bob")
    handler = ErrorLogHandler()

    async def command():
        activity.start(doing)
        await asyncio.create_task(later())  # a task it started keeps it

    async def later():
        logging.getLogger("TftAPI").addHandler(handler)
        try:
            logging.getLogger("TftAPI").error("Riot API 401 for league")
        finally:
            logging.getLogger("TftAPI").removeHandler(handler)

    asyncio.run(command())
    [rec], _ = handler.take()
    embed = report.report_embed(report.Report(rec))
    assert embed.title == "⚠️ Error in TftAPI"
    assert {f.name: f.value for f in embed.fields} == {
        "During": "/tft stats",
        "Who": "<@7> (tester)",
        "Where": "<#5> in Test server",
        "Options": "name: bob",
    }
    assert activity.current() is None  # it stayed with that command


def test_a_failed_commands_own_details_win():
    rec = record(command="/roll", user="<@7> (tester)", where="<#5> in S")
    report.add_activity(rec, Activity("/other", "<@9> (x)", "<#1> in T"))
    assert (rec.user, rec.where, getattr(rec, "during", None)) == (
        "<@7> (tester)", "<#5> in S", None,
    )  # fmt: skip


async def test_jobs_and_clicks_say_what_they_were():
    from butterbot.core.scheduling import keep_running

    seen = []

    @keep_running
    async def refresh_ranks():
        seen.append(activity.current())

    await asyncio.create_task(refresh_ranks())
    assert (
        seen[0].during.startswith("Scheduled job ")
        and "refresh_ranks" in seen[0].during
    )

    from butterbot.core.layout import OwnedLayout
    from tests.fakes import FakeInteraction

    class Panel(OwnedLayout):
        def draw(self):
            self.add_item(
                discord.ui.ActionRow(discord.ui.Button(label="Refresh", custom_id="r"))
            )

    click = FakeInteraction()
    click.data = {"custom_id": "r"}

    async def press():
        panel = Panel(click.user.id)
        panel.redraw()
        await panel.interaction_check(click)
        return activity.current()

    doing = await asyncio.create_task(press())
    assert doing.during == "Refresh on Panel" and doing.user


def test_other_errors_name_their_source_without_colour_codes():
    embed = report.report_embed(report.Report(record(msg="\x1b[31mtask died\x1b[0m")))
    assert embed.title == "⚠️ Error in Gambling"
    assert embed.description == "task died"


def test_options_text_reads_subcommands():
    data = {
        "name": "valorant",
        "options": [
            {
                "type": 1,
                "name": "stats",
                "options": [
                    {"name": "name", "value": "Ace"},
                    {"name": "tag", "value": "NA1"},
                ],
            }
        ],
    }
    assert options_text(data) == "name: Ace, tag: NA1"
    assert options_text({"name": "ping"}) == ""


def test_duration_reads_naturally():
    assert report.duration(timedelta(seconds=45)) == "45 seconds"
    assert report.duration(timedelta(minutes=1)) == "1 minute"
    assert (
        report.duration(timedelta(hours=3, minutes=5, seconds=9)) == "3 hours 5 minutes"
    )


# ---------------- Restarts and crashes ----------------


def test_startup_cards_tell_a_restart_from_a_crash():
    seen = NOW - timedelta(minutes=3)
    clean = report.startup_embed(LastRun(seen, clean=True), NOW, version="abc123 Fix")
    assert clean.title == "🟢 Butterbot restarted"
    fields = {f.name: f.value for f in clean.fields}
    assert fields["Offline for"] == "3 minutes"
    assert fields["Version"] == "abc123 Fix"

    crash = report.startup_embed(
        LastRun(seen, clean=False), NOW, crash="Traceback…\nValueError: bad"
    )
    assert crash.title.startswith("🔴")
    assert "It crashed" in crash.description and "ValueError: bad" in crash.description

    killed = report.startup_embed(LastRun(seen, clean=False), NOW)
    assert "killed" in killed.description

    failed = report.startup_embed(None, NOW, failed=["`x`: broken"])
    assert failed.title == "🟢 Butterbot started"
    assert failed.fields[-1].value == "`x`: broken"


async def test_uptime_knows_whether_the_last_stop_was_clean(db):
    now = [NOW]
    uptime = Uptime(db, lambda: now[0])
    await uptime.record_startup()
    assert uptime.last_run is None  # first start ever

    now[0] = NOW + timedelta(minutes=1)
    await uptime.record_stop()
    now[0] = NOW + timedelta(minutes=2)
    await uptime.record_startup()
    assert uptime.last_run == LastRun(NOW + timedelta(minutes=1), clean=True)

    await uptime.record_startup()  # no stop recorded in between: a crash
    assert uptime.last_run.clean is False


def test_crash_reason_is_reported_once(tmp_path):
    path = str(tmp_path / "last_crash.txt")
    assert take_crash(path) is None
    save_crash("Traceback\nRuntimeError: oops", path)
    assert take_crash(path) == "Traceback\nRuntimeError: oops"
    assert take_crash(path) is None


# ---------------- Setting it up ----------------


async def test_old_databases_get_the_new_column(tmp_path):
    async with aiosqlite.connect(tmp_path / "old.db") as conn:
        await conn.execute(
            "CREATE TABLE guild_settings (guild_id INTEGER PRIMARY KEY, "
            "mod_log_channel_id INTEGER)"
        )
        assert await add_missing_columns(conn) == [
            "guild_settings.error_log_channel_id",
            "guild_settings.crash_log_channel_id",
            "guild_settings.backups_channel_id",
            "guild_settings.servers_channel_id",
            "guild_settings.mod_log_events",
            "guild_settings.leaderboard_events",
            "guild_settings.movie_board_channel_id",
            "guild_settings.movie_board_message_id",
        ]
        assert await add_missing_columns(conn) == []  # safe on every start
        assert {"error_log_channel_id", "crash_log_channel_id"} <= await columns(
            conn, "guild_settings"
        )


def test_only_the_owner_sees_the_error_and_crash_log_options():
    owner_only = {"error_log_channel_id", "crash_log_channel_id"}
    assert not owner_only & {t.key for t in rules.visible_types(False)}
    assert owner_only <= {t.key for t in rules.visible_types(True)}


async def test_only_the_owners_overview_has_the_error_log():
    import discord

    from butterbot.features.channels.views import NotificationsPanel, Panel
    from tests.fakes import items, layout_text

    settings = {t.key: None for t in rules.TYPES}
    here = SimpleNamespace(id=5, mention="<#5>")
    guild = SimpleNamespace(id=1, get_channel_or_thread=lambda _: None)
    for owner in (True, False):
        kinds = rules.visible_types(owner)
        view = NotificationsPanel(Panel(None, guild, here, settings, 1, kinds))
        view.redraw()
        rows = [i for i in items(view) if isinstance(i, discord.ui.Section)]
        assert len(rows) == len(kinds)
        assert ("Error log" in layout_text(view)) is owner


async def test_errors_are_posted_to_every_error_log_channel(db):
    repo = GuildSettingsRepository(db)
    await repo.set(1, "error_log_channel_id", 50)
    channel = FakeChannel()
    bot = SimpleNamespace(
        channels=ChannelService(repo),
        get_channel=lambda channel_id: channel if channel_id == 50 else None,
        application_id=None,
    )
    cog = ErrorLog(bot)
    log = logging.getLogger("test.errorlog")
    log.addHandler(cog.handler)
    try:
        for _ in range(3):
            log.error("payout failed")
        for n in range(7):
            log.error(f"different error {n}")
        log.info("all good")  # not posted
    finally:
        log.removeHandler(cog.handler)

    await cog.post_errors.coro(cog)
    titles = [m["embed"].title for m in channel.sent]
    assert titles[0] == "⚠️ Error in test.errorlog (×3)"
    assert len(titles) == 6  # five reports, then how many were left out
    assert titles[-1] == "⚠️ 3 more errors not shown"

    await cog.post_errors.coro(cog)  # nothing new: nothing posted
    assert len(channel.sent) == 6


def test_handler_keeps_a_bounded_backlog():
    handler = ErrorLogHandler(keep=2)
    for _ in range(5):
        handler.emit(record())
    records, dropped = handler.take()
    assert len(records) == 2 and dropped == 3


async def test_crashes_and_connection_trouble_go_to_the_crash_log(db):
    repo = GuildSettingsRepository(db)
    await repo.set(1, "error_log_channel_id", 50)
    await repo.set(1, "crash_log_channel_id", 60)
    await repo.set(2, "error_log_channel_id", 70)  # no crash log: falls back
    channels = {50: FakeChannel(), 60: FakeChannel(), 70: FakeChannel()}
    bot = SimpleNamespace(
        channels=ChannelService(repo),
        get_channel=channels.get,
        application_id=None,
    )
    cog = ErrorLog(bot)
    cog.handler.emit(record(msg="payout failed"))
    cog.handler.emit(
        record(name="discord.gateway", level=logging.WARNING, msg="heartbeat blocked")
    )
    await cog.post_errors.coro(cog)

    def titles(channel_id):
        return [m["embed"].title for m in channels[channel_id].sent]

    assert titles(50) == ["⚠️ Error in Gambling"]  # errors only
    assert [t.split(" in ")[-1] for t in titles(60)] == ["discord.gateway"]
    assert len(titles(70)) == 2  # both, since server 2 has no crash log

    await cog.post(
        report.reconnected_embed(timedelta(minutes=5)), key="crash_log_channel_id"
    )
    assert len(titles(50)) == 1 and len(titles(60)) == 2 and len(titles(70)) == 3


# ---------------- What changed since the last start ----------------


def git_log(*commits: tuple[str, str]) -> str:
    """What `git log --format=%s%x1f%b%x1e` prints for these commits."""
    return "".join(f"{s}{report.FIELD}{b}{report.RECORD}\n" for s, b in commits)


def test_changes_read_merges_as_pr_titles():
    log = git_log(
        ("Merge pull request #44 from me/feat/help", "Help marks mod commands\n"),
        ("Fix a typo", ""),
        ("Merge pull request #43 from me/deploy", ""),
    )
    assert report.parse_changes(log) == [
        report.Change("Help marks mod commands", 44),
        report.Change("Fix a typo"),
        report.Change("Merge pull request #43 from me/deploy", 43),
    ]
    assert report.parse_changes("") == []

    url = "https://github.com/o/r"
    text = report.changes_text(report.parse_changes(log), url)
    assert text.splitlines()[0] == f"• [#44]({url}/pull/44) Help marks mod commands"
    assert "• Fix a typo" in text

    many = [report.Change(f"c{i}") for i in range(12)]
    assert report.changes_text(many).endswith("…and 2 more")


def test_startup_card_lists_what_changed():
    seen = NOW - timedelta(minutes=1)
    changes = [report.Change("Help marks mod commands", 44)]
    updated = report.startup_embed(
        LastRun(seen, clean=True), NOW, changes=changes, repo_url="https://x/r"
    )
    assert updated.title == "🆕 Butterbot updated"
    fields = {f.name: f.value for f in updated.fields}
    assert (
        fields["📝 What changed"]
        == "• [#44](https://x/r/pull/44) Help marks mod commands"
    )

    same = report.startup_embed(LastRun(seen, clean=True), NOW, changes=[])
    assert same.title == "🟢 Butterbot restarted"
    assert "no new code" in same.description
    assert "📝 What changed" not in {f.name for f in same.fields}

    unknown = report.startup_embed(LastRun(seen, clean=True), NOW)
    assert "an update, a restart or /restart" in unknown.description


async def test_startup_remembers_the_commit(db, monkeypatch):
    from types import SimpleNamespace

    from butterbot.features.errorlog import cog as errorlog

    bot = SimpleNamespace(database=db)
    log = errorlog.ErrorLog(bot)
    assert await log._changes("aaa") is None  # nothing saved yet
    await log._save_commit("aaa")
    assert await log._changes("aaa") == []
    monkeypatch.setattr(
        errorlog, "changes_since", lambda old: [report.Change(f"since {old}")]
    )
    assert await log._changes("bbb") == [report.Change("since aaa")]


async def test_a_test_branch_lists_nothing_and_the_merge_lists_it_once(db, monkeypatch):
    """Testing a branch on the server, then merging it, announces the change
    once: at the merge, not at the test too."""
    from types import SimpleNamespace

    from butterbot.core import git
    from butterbot.features.errorlog import cog as errorlog

    where = {"branch": "main", "head": "m0"}
    monkeypatch.setattr(git, "head_commit", lambda: where["head"])
    monkeypatch.setattr(git, "current_branch", lambda: where["branch"])
    monkeypatch.setattr(git, "repo_url", lambda: None)
    monkeypatch.setattr(
        errorlog,
        "changes_since",
        lambda old: [report.Change(f"{old}..{where['head']}")],
    )
    monkeypatch.setattr(errorlog, "take_crash", lambda: None)
    monkeypatch.setattr(git, "run", lambda *args: where["head"])  # the short sha

    async def start(branch: str, head: str):
        where.update(branch=branch, head=head)
        version = "1.18.0" if branch == "main" else None  # as main.py sets it
        log = errorlog.ErrorLog(
            SimpleNamespace(database=db, guilds=[], version=version)
        )
        posted = []

        async def post(*embeds, key=None):
            posted.extend(embeds)

        log.post = post
        await log.on_ready()
        return posted[0]

    def fields(embed) -> dict[str, str]:
        return {f.name: f.value for f in embed.fields}

    await start("main", "m0")  # the bot was on main
    test = fields(await start("fix/thing", "b1"))
    assert "📝 What changed" not in test
    assert "fix/thing" in test["🧪 Testing a branch"]
    assert test["Version"] == "`b1`"  # not the branch's unreleased version
    merged = fields(await start("main", "m1"))
    assert "m0..m1" in merged["📝 What changed"]  # since the last main start
    assert "🧪 Testing a branch" not in merged
    assert merged["Version"] == "v1.18.0 • `m1`"


def test_repo_url_from_remote(monkeypatch):
    from butterbot.core import git

    for remote in (
        "https://github.com/o/r.git",
        "git@github.com:o/r.git",
        "https://github.com/o/r",
    ):
        monkeypatch.setattr(git, "run", lambda *a, r=remote: r)
        assert git.repo_url() == "https://github.com/o/r"
    monkeypatch.setattr(git, "run", lambda *a: "https://gitlab.com/o/r.git")
    assert git.repo_url() is None


def test_which_checkouts_are_a_branch_under_test(monkeypatch):
    from butterbot.core import git

    for branch, testing in (("main", None), (None, None), ("fix/x", "fix/x")):
        monkeypatch.setattr(git, "current_branch", lambda b=branch: b)
        assert git.branch_under_test() == testing


def test_a_detached_checkout_is_released_only_if_main_has_it(monkeypatch):
    from butterbot.core import git

    monkeypatch.setattr(git, "current_branch", lambda: "HEAD")
    for on_main, testing in ((True, None), (False, "detached at abc1234")):

        def run(*args, on_main=on_main):
            if args[0] == "merge-base":
                return "" if on_main else None  # exit 0 or 1
            return "abc1234"

        monkeypatch.setattr(git, "run", run)
        assert git.branch_under_test() == testing


def test_changes_since_reads_real_git():
    from butterbot.core import git
    from butterbot.features.errorlog import cog as errorlog

    head = git.head_commit()
    if head is None:
        return  # not a git checkout
    assert errorlog.changes_since(head) == []
    assert errorlog.changes_since("0" * 40) is None  # not in the history
