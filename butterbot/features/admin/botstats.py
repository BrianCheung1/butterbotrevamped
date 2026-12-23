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
from butterbot.core.embeds import Icon, compact, money
from butterbot.core.layout import OwnedLayout
from butterbot.core.views import UNTIL_RESTART, tab_button
from butterbot.features.admin.repository import DataStats, UsageTotals

PROCESS_STARTED = time.monotonic()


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


def _header(bot, title: str) -> discord.Embed:
    embed = embeds.info(f"{Icon.STATS} Butterbot • {title}")
    embed.set_thumbnail(url=bot.user.display_avatar.url)
    if version := getattr(bot, "version", None):
        embed.set_footer(text=f"Butterbot v{version}")
    return embed


def overview_embed(bot) -> discord.Embed:
    embed = _header(bot, "Overview")
    guilds = bot.guilds
    members = sum(g.member_count or 0 for g in guilds)
    text = sum(len(g.text_channels) for g in guilds)
    voice = sum(len(g.voice_channels) for g in guilds)
    largest = max(guilds, key=lambda g: g.member_count or 0, default=None)
    version = getattr(bot, "version", None)
    fields = {
        "🔖 Version": f"v{version}" if version else "–",  # e.g. a test branch
        "🏓 Ping": f"{bot.latency * 1000:.0f} ms",
        "⏱️ Uptime": format_uptime(utcnow() - bot.start_time),
        "📅 Created": embeds.date(bot.user.created_at),
        "🌐 Servers": f"{len(guilds):,}",
        "👥 Members": f"{members:,} ({len(bot.users):,} cached users)",
        "💬 Channels": f"{text:,} text • {voice:,} voice",
        "😀 Emojis": f"{len(bot.emojis):,}",
        "🏆 Largest server": f"{largest.name} ({largest.member_count:,})"
        if largest
        else "–",
        "🧵 Shards": str(bot.shard_count or 1),
    }
    for name, value in fields.items():
        embed.add_field(name=name, value=value)
    return embed


def system_embed(bot, ver: Version) -> discord.Embed:
    embed = _header(bot, "System")
    memory = memory_used()
    fields = {
        "🐍 Python": f"{platform.python_version()} ({platform.python_implementation()})",
        "📦 discord.py": discord.__version__,
        "🧠 Memory": size(memory) if memory is not None else "–",
        "⚙️ CPU": f"{cpu_share():.1f}% of a core (average)\n"
        f"{os.cpu_count() or '?'} cores on the host",
        "🔊 Voice connections": str(len(bot.voice_clients)),
        "🏷️ Process": f"PID {os.getpid()}",
    }
    for name, value in fields.items():
        embed.add_field(name=name, value=value)
    if ver.commit:
        when = f" • {embeds.relative(ver.committed)}" if ver.committed else ""
        embed.add_field(
            name="🔖 Version",
            value=(f"**v{bot.version}** • " if getattr(bot, "version", None) else "")
            + f"`{ver.commit}` on `{ver.branch}`{when}\n"
            f"{embeds.clip(ver.message or '', 200)}",
            inline=False,
        )
    failed = getattr(bot, "failed_cogs", None)
    embed.add_field(
        name="🧩 Features",
        value=f"{len(bot.cogs)} loaded"
        + (f" • ⚠️ failed: {', '.join(failed)}" if failed else " • none failed"),
        inline=False,
    )
    return embed


def data_embed(bot, data: DataStats) -> discord.Embed:
    embed = _header(bot, "Data")
    g = data.games_played
    fields = {
        "🗄️ Database": size(data.file_size) if data.file_size is not None else "–",
        "👤 Accounts": f"{data.accounts:,}",
        "💰 Coins": f"{money(data.wallets + data.banks)}\n"
        f"Wallets {compact(data.wallets)} • Banks {compact(data.banks)}",
        "🎲 Games played": f"Roll {g.get('rolls', 0):,} • Blackjack "
        f"{g.get('blackjacks', 0):,}\nSlots {g.get('slots', 0):,}",
        "🦹 Heists & steals": f"{data.heists:,} heist joins\n{data.steals:,} steals "
        f"({compact(data.stolen)} taken)",
        "⛏️ Work": f"{data.mined:,} mined • {data.fished:,} fished",
        "🎯 Valorant": f"{data.valorant_players:,} players\n"
        f"{data.valorant_games:,} games saved",
        "🎬 Movies": f"{data.movies:,}",
        "📝 Releases announced": f"{data.releases:,}",
        "📉 Downtime": f"{format_uptime(data.downtime)} over {data.downtimes:,} "
        "outages",
    }
    for name, value in fields.items():
        embed.add_field(name=name, value=value)
    return embed


def _rate(errors: int, runs: int) -> str:
    return f"{errors:,}" + (f" ({errors / runs * 100:.1f}%)" if runs else "")


def commands_embed(
    bot, groups: dict[str, list], all_time: UsageTotals | None = None
) -> discord.Embed:
    embed = _header(bot, "Commands")
    uses: Counter = getattr(bot, "command_uses", Counter())
    errors = getattr(bot, "command_errors", 0)
    total = sum(len(cmds) for cmds in groups.values())
    ran = sum(uses.values())
    embed.add_field(name="⌨️ Commands", value=f"{total} in {len(groups)} features")
    if all_time is not None:
        embed.add_field(
            name="▶️ Run",
            value=f"{all_time.uses:,} all time\n{ran:,} since start",
        )
        embed.add_field(
            name="❌ Errors",
            value=f"{_rate(all_time.errors, all_time.uses)} all time\n"
            f"{_rate(errors, ran)} since start",
        )
        top, label = all_time.top, "all time"
    else:
        embed.add_field(name="▶️ Run since start", value=f"{ran:,}")
        embed.add_field(name="❌ Errors since start", value=_rate(errors, ran))
        top, label = uses.most_common(10), "since start"
    embed.add_field(
        name=f"🔥 Most used ({label})",
        value="\n".join(f"`/{name}` • {count:,}" for name, count in top)
        or "Nothing yet.",
        inline=False,
    )
    api = getattr(bot.get_cog("Valorant"), "api", None)
    if api is not None:
        left = api.quota_left()
        embed.add_field(
            name="🎯 Valorant API",
            value=f"{left} requests left this minute"
            if left is not None
            else "Full quota available",
            inline=False,
        )
    return embed


def every(loop) -> str:
    """How often a job runs: "Daily", "Every 6 h", "Every 2 min"."""
    if loop.time:
        return "Daily" if len(loop.time) == 1 else f"{len(loop.time)} times a day"
    for amount, unit in ((loop.hours, "h"), (loop.minutes, "min"), (loop.seconds, "s")):
        if amount:
            return f"Every {amount:g} {unit}"
    return "Constantly"


def job_field(job: scheduling.Job) -> tuple[str, str]:
    """A job's field name and value: what it does, status, schedule, last
    and next run, and its progress."""
    running = job.loop.is_running()
    last = job.last
    if last and not last.ok:
        icon, ran = (
            "⚠️",
            f"last run **failed** {embeds.relative(last.at)} (see error log)",
        )
    elif last:
        icon, ran = ("🟢" if running else "✅"), f"last ran {embeds.relative(last.at)}"
    else:
        icon, ran = ("🟢" if running else "⏹️"), "hasn't run yet"
    parts = [every(job.loop), ran]
    if running and (upcoming := job.loop.next_iteration):
        parts.append(f"next {embeds.relative(upcoming)}")
    elif not running:
        parts.append("finished" if last and last.ok else "stopped")
    value = " • ".join(parts)
    if job.about:
        value = f"-# {job.about}\n{value}"
    if job.note:
        value += f"\n{job.note}"
    return f"{icon} {job.name}", value


def jobs_embed(bot) -> discord.Embed:
    embed = _header(bot, "Jobs")
    found = scheduling.jobs()
    if not found:
        embed.description = "No scheduled jobs are running."
    for job in found:
        name, value = job_field(job)
        embed.add_field(name=name, value=value, inline=False)
    if busy := scheduling.activities():
        embed.add_field(
            name="⏳ Other background work",
            value="\n".join(f"**{name}** • {text}" for name, text in busy.items()),
            inline=False,
        )
    return embed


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
    (uptime, memory and jobs go stale on a panel that stays open)."""

    def __init__(
        self,
        owner_id: int,
        pages: dict[str, discord.Embed],
        build: Callable[[], Awaitable[dict[str, discord.Embed]]] | None = None,
    ) -> None:
        super().__init__(
            owner_id, hint="Run `/bot-stats` to open your own.", timeout=UNTIL_RESTART
        )
        self.pages = pages
        self.build = build
        self.tab = "overview"

    def embed(self) -> discord.Embed:
        return self.pages[self.tab]

    def draw(self) -> None:
        page = self.embed()
        self.add_item(layout.card(*layout.from_embed(page), color=page.color))
        tabs = [
            tab_button(label, emoji, key == self.tab, self._open(key))
            for key, (label, emoji) in TABS.items()
        ]
        self.add_item(layout.row(*tabs))
        if self.build is not None:
            self.add_item(
                layout.row(layout.button("Refresh", self._refresh, emoji="🔄"))
            )

    def _open(self, key: str):
        async def open_tab(interaction: discord.Interaction) -> None:
            self.tab = key
            await self.show(interaction)

        return open_tab

    async def _refresh(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()  # reading the database takes a moment
        self.pages = await self.build()
        await self.show(interaction)
