"""/bot-stats: everything about the running bot, on five tabs."""

import ctypes
import os
import platform
import sys
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import discord

from butterbot.core import embeds, git, layout, scheduling
from butterbot.core.clock import utcnow
from butterbot.core.embeds import Icon, money_short, plural
from butterbot.core.layout import OwnedLayout
from butterbot.core.views import tab_button
from butterbot.features.admin.repository import DataStats, UsageTotals

PROCESS_STARTED = time.monotonic()
STATS_TIMEOUT = 900  # seconds: its numbers go stale on a panel left open


def format_uptime(elapsed: timedelta) -> str:
    """3d 4h 5m 6s, leaving out leading zero units."""
    seconds = int(elapsed.total_seconds())
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    parts = [(days, "d"), (hours, "h"), (minutes, "m"), (seconds, "s")]
    while len(parts) > 1 and parts[0][0] == 0:
        parts.pop(0)
    return " ".join(f"{value}{unit}" for value, unit in parts)


def size(n: float) -> str:
    """1536 -> '1.5 KB'."""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


# ---------------- System ----------------


def memory_used() -> int | None:
    """This process's memory in bytes (resident set), without extra packages."""
    try:
        if sys.platform == "win32":

            class Counters(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            from ctypes import wintypes

            counters = Counters()
            counters.cb = ctypes.sizeof(Counters)
            kernel32 = ctypes.WinDLL("kernel32")
            # Declared types matter: the process handle is 64-bit.
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            read = kernel32.K32GetProcessMemoryInfo
            read.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            read.restype = wintypes.BOOL
            ok = read(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
            return counters.WorkingSetSize if ok else None
        status = Path("/proc/self/status")
        if status.exists():
            for line in status.read_text().splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == "darwin" else peak * 1024
    except Exception:
        return None


def cpu_share() -> float:
    """Average CPU use since the bot started, as % of one core."""
    elapsed = time.monotonic() - PROCESS_STARTED
    return 100 * time.process_time() / elapsed if elapsed > 0 else 0.0


@dataclass
class Version:
    commit: str | None
    branch: str | None
    message: str | None
    committed: datetime | None


def version() -> Version:
    stamp = git.run("log", "-1", "--format=%ct")
    return Version(
        commit=git.run("rev-parse", "--short", "HEAD") or None,
        branch=git.current_branch(),
        message=git.run("log", "-1", "--format=%s") or None,
        committed=datetime.fromtimestamp(int(stamp), UTC) if stamp else None,
    )


# ---------------- Data ----------------


# ---------------- Tabs ----------------


def _top(bot, title: str, lines: str) -> discord.ui.Item:
    """The tab's heading and first lines, beside the bot's avatar."""
    body = f"## {Icon.STATS} Butterbot • {title}\n{lines}"
    avatar = getattr(getattr(bot, "user", None), "display_avatar", None)
    return layout.top(body, avatar and avatar.url, "Butterbot's avatar")


def _version_line(bot) -> str:
    version = getattr(bot, "version", None)
    return f"**v{version}**" if version else "A branch under test"


def overview_items(bot) -> list:
    guilds = bot.guilds
    members = sum(g.member_count or 0 for g in guilds)
    text = sum(len(g.text_channels) for g in guilds)
    voice = sum(len(g.voice_channels) for g in guilds)
    largest = max(guilds, key=lambda g: g.member_count or 0, default=None)
    top = (
        f"{_version_line(bot)} • {bot.latency * 1000:.0f} ms ping\n"
        f"Up **{format_uptime(utcnow() - bot.start_time)}** • "
        f"made {embeds.date(bot.user.created_at)}"
    )
    reach = [
        f"🌐 Servers • **{len(guilds):,}**",
        # Someone in 3 servers counts 3 times; the bot's users once each
        f"👥 Members • **{members:,}** across servers",
        f"🧑 People • **{len(bot.users):,}** different",
        f"💬 Channels • {text:,} text • {voice:,} voice",
        f"😀 Emojis • **{len(bot.emojis):,}**",
    ]
    if largest:
        reach.append(f"🏆 Largest • {largest.name} • {largest.member_count:,}")
    return [_top(bot, "Overview", top), layout.divider(), layout.text("\n".join(reach))]


def system_items(bot, ver: Version) -> list:
    memory = memory_used()
    top = (
        f"🧠 Memory • **{size(memory) if memory is not None else '–'}**\n"
        f"⚙️ CPU • **{cpu_share():.1f}%** of a core • {os.cpu_count() or '?'} cores"
    )
    runs = [
        f"🐍 Python • {platform.python_version()} ({platform.python_implementation()})",
        f"📦 discord.py • {discord.__version__}",
        f"🔊 Voice • {plural(len(bot.voice_clients), 'connection')}",
    ]
    failed = getattr(bot, "failed_cogs", None)
    runs.append(
        f"🧩 Features • **{len(bot.cogs)}** loaded • "
        + (f"⚠️ failed: {', '.join(failed)}" if failed else "none failed")
    )
    items = [_top(bot, "System", top), layout.divider(), layout.text("\n".join(runs))]
    if ver.commit:
        when = f" • {embeds.relative(ver.committed)}" if ver.committed else ""
        items += [
            layout.divider(),
            layout.text(
                f"🔖 {_version_line(bot)} • `{ver.commit}` on `{ver.branch}`{when}\n"
                f"{embeds.clip(ver.message or '', 200)}"
            ),
        ]
    return items


def _labelled_table(title: str, rows: list[list[str]]) -> discord.ui.Item:
    """A bold label over a two-column table (names, numbers on the right)."""
    return layout.text(f"**{title}**\n" + embeds.table(rows, right={1}))


def data_items(bot, data: DataStats) -> list:
    g = data.games_played
    file_size = size(data.file_size) if data.file_size is not None else "–"
    top = (
        f"🗄️ Database • **{file_size}**\n"
        f"📉 Downtime • {format_uptime(data.downtime)} over "
        f"{plural(data.downtimes, 'outage')}"
    )
    economy = [
        ["Accounts", f"{data.accounts:,}"],
        ["Coins", money_short(data.wallets + data.banks)],
        [" in wallets", money_short(data.wallets)],
        [" in banks", money_short(data.banks)],
        ["Heist joins", f"{data.heists:,}"],
        ["Steals", f"{data.steals:,}"],
        [" taken", money_short(data.stolen)],
    ]
    games = [
        ["Roll", f"{g.get('rolls', 0):,}"],
        ["Blackjack", f"{g.get('blackjacks', 0):,}"],
        ["Slots", f"{g.get('slots', 0):,}"],
        ["Mined", f"{data.mined:,}"],
        ["Fished", f"{data.fished:,}"],
    ]
    saved = [
        ["Valorant players", f"{data.valorant_players:,}"],
        ["Valorant games", f"{data.valorant_games:,}"],
        ["Movies", f"{data.movies:,}"],
        ["Releases announced", f"{data.releases:,}"],
    ]
    return [
        _top(bot, "Data", top),
        _labelled_table("💰 Economy", economy),
        _labelled_table("🎲 Played", games),
        _labelled_table("💾 Saved", saved),
    ]


def _rate(errors: int, runs: int) -> str:
    return f"{errors:,}" + (f" ({errors / runs * 100:.1f}%)" if runs else "")


# A command name in the Commands table, cut to fit a phone with its numbers.
COMMAND_WIDTH = 18


def commands_items(
    bot, groups: dict[str, list], all_time: UsageTotals | None = None
) -> list:
    uses: Counter = getattr(bot, "command_uses", Counter())
    errors = getattr(bot, "command_errors", 0)
    total = sum(len(cmds) for cmds in groups.values())
    ran = sum(uses.values())
    lines = [f"⌨️ **{total}** commands in {plural(len(groups), 'feature')}"]
    if all_time is not None:
        lines += [
            f"▶️ Run • **{all_time.uses:,}** • {ran:,} since start",
            f"❌ Errors • **{_rate(all_time.errors, all_time.uses)}** • "
            f"{_rate(errors, ran)} since start",
        ]
        top, label = all_time.top, "all time"
    else:
        lines += [
            f"▶️ Run since start • **{ran:,}**",
            f"❌ Errors since start • **{_rate(errors, ran)}**",
        ]
        top, label = (
            [(name, n, None) for name, n in uses.most_common(10)],
            "since start",
        )
    items = [_top(bot, "Commands", "\n".join(lines))]
    if top:
        rows = [["Command", "Runs", "Err"]] + [
            ["/" + embeds.clip(name, COMMAND_WIDTH - 1), f"{n:,}",
             "-" if errs is None else f"{errs:,}"]
            for name, n, errs in top
        ]  # fmt: skip
        items.append(_labelled_table(f"🔥 Most used ({label})", rows))
    else:
        items.append(layout.text("🔥 Nothing run yet."))
    api = getattr(bot.get_cog("Valorant"), "api", None)
    if api is not None:
        left = api.quota_left()
        items += [
            layout.divider(),
            layout.text(
                f"🎯 Valorant API • **{left}** requests left this minute"
                if left is not None
                else "🎯 Valorant API • full quota available"
            ),
        ]
    return items


def every(loop) -> str:
    """How often a job runs: "Daily", "Every 6 h", "Every 2 min"."""
    if loop.time:
        return "Daily" if len(loop.time) == 1 else f"{len(loop.time)} times a day"
    for amount, unit in ((loop.hours, "h"), (loop.minutes, "min"), (loop.seconds, "s")):
        if amount:
            return f"Every {amount:g} {unit}"
    return "Constantly"


def span(seconds: float) -> str:
    """A length of time in one short unit, for the jobs table: "45s", "5m",
    "6h", "2d"."""
    seconds = max(0, round(seconds))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def every_short(loop) -> str:
    """every(), in the table: "1d", "6h", "2m"."""
    if loop.time:
        return "1d" if len(loop.time) == 1 else f"{len(loop.time)}/d"
    total = (loop.hours or 0) * 3600 + (loop.minutes or 0) * 60 + (loop.seconds or 0)
    return span(total) if total else "-"


def failed(job: scheduling.Job) -> bool:
    return job.last is not None and not job.last.ok


def next_short(job: scheduling.Job, now: datetime) -> str:
    """When it runs next, in the table; "done" or "off" once it stopped."""
    if not job.loop.is_running():
        return "done" if job.last and job.last.ok else "off"
    upcoming = job.loop.next_iteration
    return span((upcoming - now).total_seconds()) if upcoming else "now"


def status_icon(job: scheduling.Job) -> str:
    if failed(job):
        return "⚠️"
    if job.loop.is_running():
        return "🟢"
    return "✅" if job.last else "⏹️"


def feature_and_job(job: scheduling.Job) -> tuple[str, str]:
    """ "Valorant • Refetch games" -> ("Valorant", "Refetch games")."""
    feature, _, name = job.name.rpartition(" • ")
    return feature, name


def jobs_table(found: list[scheduling.Job], now: datetime) -> str:
    """Every job under its feature, with how often and when next it runs; a
    failed one has "!" before its name (and shows red on desktop)."""
    rows, colors, last = [["Job", "Every", "Next"]], [None], None
    for job in found:
        feature, name = feature_and_job(job)
        if feature != last:
            rows.append([feature or "Other", "", ""])
            colors.append(None)
            last = feature
        mark = "!" if failed(job) else " "
        rows.append([mark + embeds.clip(name, 18), every_short(job.loop),
                     next_short(job, now)])  # fmt: skip
        colors.append("red" if failed(job) else None)
    return embeds.table(rows, right={1, 2}, colors=colors)


def jobs_summary(found: list[scheduling.Job]) -> str:
    running = sum(1 for j in found if j.loop.is_running())
    bad = [j.name for j in found if failed(j)]
    parts = [f"**{running}** running"]
    if stopped := len(found) - running:
        parts.append(f"{stopped} stopped")
    parts.append(f"⚠️ **{len(bad)}** failed" if bad else "none failed")
    return " • ".join(parts)


def job_details(job: scheduling.Job) -> str:
    """One job, for the details under the menu: what it does, its schedule,
    last and next run, and its progress."""
    running = job.loop.is_running()
    last = job.last
    if last and not last.ok:
        ran = f"last run **failed** {embeds.relative(last.at)} (see error log)"
    elif last:
        ran = f"last ran {embeds.relative(last.at)}"
    else:
        ran = "hasn't run yet"
    parts = [every(job.loop), ran]
    if running and (upcoming := job.loop.next_iteration):
        parts.append(f"next {embeds.relative(upcoming)}")
    elif not running:
        parts.append("finished" if last and last.ok else "stopped")
    lines = [f"**{status_icon(job)} {job.name}**"]
    if job.about:
        lines.append(job.about)
    lines.append(" • ".join(parts))
    if job.note:
        lines.append(job.note)
    return "\n".join(lines)


def progress_lines(found: list[scheduling.Job]) -> str:
    """The jobs with live progress, and other background work."""
    lines = [f"**{j.name}** • {j.note}" for j in found if j.note]
    lines += [
        f"⏳ **{name}** • {text}" for name, text in scheduling.activities().items()
    ]
    return "\n".join(lines)


def jobs_items(bot, picked: str | None = None, now: datetime | None = None) -> list:
    """The Jobs tab (built as V2 items, not an embed): a table of every job,
    their live progress, and the picked job's details above the menu (the
    view adds the menu)."""
    now = now or utcnow()
    found = scheduling.jobs()
    title = f"## {Icon.STATS} Butterbot • Jobs"
    if not found:
        return [layout.text(f"{title}\nNo scheduled jobs are running.")]
    items = [
        _top(bot, "Jobs", jobs_summary(found)),
        layout.text(jobs_table(found, now)),
    ]
    if progress := progress_lines(found):
        items += [layout.divider(), layout.text(progress)]
    job = next((j for j in found if j.name == picked), None)
    if job is not None:
        items += [layout.divider(), layout.text(job_details(job))]
    return items


def job_options(picked: str | None) -> list[discord.SelectOption]:
    return [
        discord.SelectOption(
            label=job.name[:100], value=job.name[:100], emoji=status_icon(job),
            description=job.about[:100] or None, default=job.name == picked,
        )
        for job in scheduling.jobs()[:25]
    ]  # fmt: skip


TABS = {
    "overview": ("Overview", Icon.STATS),
    "system": ("System", "💻"),
    "data": ("Data", "🗄️"),
    "commands": ("Commands", "⌨️"),
    "jobs": ("Jobs", "⏱️"),
}


class BotStatsView(OwnedLayout):
    """The five tabs (V2): the open tab's page in a card, tabs and Refresh
    under it. The pages are built when the command runs and again on Refresh
    (uptime, memory and jobs go stale on a panel that stays open), and it
    greys out after STATS_TIMEOUT so an old one isn't read as current."""

    def __init__(
        self,
        owner_id: int,
        pages: dict[str, list[discord.ui.Item]],
        build: Callable[[], Awaitable[dict[str, list[discord.ui.Item]]]] | None = None,
        bot=None,
    ) -> None:
        super().__init__(
            owner_id, hint="Run `/bot-stats` to open your own.", timeout=STATS_TIMEOUT
        )
        self.pages = pages
        self.build = build
        self.bot = bot  # for the Jobs tab, drawn fresh each time
        self.tab = "overview"
        self.job: str | None = None  # the job picked in the Jobs tab's menu

    def draw(self) -> None:
        if self.tab == "jobs":
            self.add_item(layout.card(*self._jobs_items()))
        else:
            self.add_item(layout.card(*self.pages[self.tab]))
        tabs = [
            tab_button(label, emoji, key == self.tab, self._open(key))
            for key, (label, emoji) in TABS.items()
        ]
        self.add_item(layout.row(*tabs))
        if self.build is not None:
            self.add_item(
                layout.row(layout.button("Refresh", self._refresh, emoji="🔄"))
            )

    def _jobs_items(self) -> list:
        items = jobs_items(self.bot, self.job)
        if options := job_options(self.job):
            menu = discord.ui.Select(placeholder="Job details...", options=options)
            menu.callback = self._pick_job
            items.append(layout.row(menu))
        return items

    async def _pick_job(self, interaction: discord.Interaction) -> None:
        self.job = interaction.data["values"][0]
        await self.show(interaction)

    def _open(self, key: str):
        async def open_tab(interaction: discord.Interaction) -> None:
            self.tab = key
            await self.show(interaction)

        return open_tab

    async def _refresh(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()  # reading the database takes a moment
        self.pages = await self.build()
        await self.show(interaction)
