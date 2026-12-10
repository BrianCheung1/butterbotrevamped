"""/bot-stats: everything about the running bot, on four tabs."""

import asyncio
import ctypes
import os
import platform
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Icon, compact, money

PROCESS_STARTED = time.monotonic()
ROOT = Path(__file__).resolve().parents[3]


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


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None if out.returncode == 0 else None


@dataclass
class Version:
    commit: str | None
    branch: str | None
    message: str | None
    committed: datetime | None


def version() -> Version:
    stamp = _git("log", "-1", "--format=%ct")
    return Version(
        commit=_git("rev-parse", "--short", "HEAD"),
        branch=_git("rev-parse", "--abbrev-ref", "HEAD"),
        message=_git("log", "-1", "--format=%s"),
        committed=datetime.fromtimestamp(int(stamp)) if stamp else None,
    )


# ---------------- Data ----------------


@dataclass
class DataStats:
    tables: dict[str, int] = field(default_factory=dict)
    file_size: int | None = None
    accounts: int = 0
    wallets: int = 0
    banks: int = 0
    games_played: dict[str, int] = field(default_factory=dict)
    heists: int = 0
    steals: int = 0
    stolen: int = 0
    mined: int = 0
    fished: int = 0
    valorant_players: int = 0
    valorant_games: int = 0
    movies: int = 0
    patch_notes: int = 0
    messages_logged: int = 0
    downtime: timedelta = timedelta()
    downtimes: int = 0


async def _value(conn, sql: str) -> int:
    try:
        async with conn.execute(sql) as cursor:
            row = await cursor.fetchone()
        return int(row[0] or 0) if row else 0
    except Exception:
        return 0


async def collect_data(conn, db_path: str | None) -> DataStats:
    stats = DataStats()
    async with conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ) as cursor:
        names = [row[0] for row in await cursor.fetchall()]
    for name in names:
        stats.tables[name] = await _value(conn, f'SELECT COUNT(*) FROM "{name}"')
    if db_path:
        stats.file_size = sum(
            os.path.getsize(p)
            for p in (db_path, f"{db_path}-wal", f"{db_path}-shm")
            if os.path.exists(p)
        )
    v = lambda sql: _value(conn, sql)  # noqa: E731
    stats.accounts = await v("SELECT COUNT(*) FROM users")
    stats.wallets = await v("SELECT SUM(balance) FROM users")
    stats.banks = await v("SELECT SUM(bank_balance) FROM user_bank_stats")
    for game in ("rolls", "blackjacks", "slots"):
        stats.games_played[game] = await v(
            f"SELECT SUM({game}_played) FROM user_game_stats"
        )
    stats.heists = await v("SELECT SUM(heists_joined) FROM user_heist_stats")
    stats.steals = await v("SELECT SUM(steals_attempted) FROM user_steal_stats")
    stats.stolen = await v("SELECT SUM(total_amount_stolen) FROM user_steal_stats")
    stats.mined = await v("SELECT SUM(total_mining) FROM user_work_stats")
    stats.fished = await v("SELECT SUM(total_fishing) FROM user_work_stats")
    stats.valorant_players = stats.tables.get("players", 0)
    stats.valorant_games = stats.tables.get("valorant_games", 0)
    stats.movies = stats.tables.get("movies", 0)
    stats.patch_notes = stats.tables.get("patch_notes", 0)
    stats.messages_logged = stats.tables.get("message_logs", 0)
    stats.downtimes = stats.tables.get("bot_downtime", 0)
    seconds = await v(
        "SELECT SUM(strftime('%s', ended_at) - strftime('%s', started_at)) "
        "FROM bot_downtime"
    )
    stats.downtime = timedelta(seconds=max(0, seconds))
    return stats


# ---------------- Tabs ----------------


def _header(bot, title: str) -> discord.Embed:
    embed = embeds.info(f"{Icon.STATS} {bot.user.display_name} • {title}")
    embed.set_thumbnail(url=bot.user.display_avatar.url)
    return embed


def overview_embed(bot) -> discord.Embed:
    embed = _header(bot, "Overview")
    guilds = bot.guilds
    members = sum(g.member_count or 0 for g in guilds)
    text = sum(len(g.text_channels) for g in guilds)
    voice = sum(len(g.voice_channels) for g in guilds)
    largest = max(guilds, key=lambda g: g.member_count or 0, default=None)
    started = discord.utils.format_dt(bot.start_time.astimezone(), "R")
    fields = {
        "🏓 Ping": f"{bot.latency * 1000:.0f} ms",
        "⏱️ Uptime": f"{format_uptime(datetime.now() - bot.start_time)}\n"
        f"since {started}",
        "📅 Bot created": discord.utils.format_dt(bot.user.created_at, "D"),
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
    tasks = len(asyncio.all_tasks())
    fields = {
        "🐍 Python": f"{platform.python_version()} ({platform.python_implementation()})",
        "📦 discord.py": discord.__version__,
        "💻 OS": f"{platform.system()} {platform.release()}",
        "🧠 Memory": size(memory) if memory is not None else "–",
        "⚙️ CPU": f"{cpu_share():.1f}% of a core (average)\n"
        f"{os.cpu_count() or '?'} cores on the host",
        "🔁 Async tasks": f"{tasks:,}",
        "📨 Message cache": f"{len(bot.cached_messages):,} messages",
        "🔊 Voice connections": str(len(bot.voice_clients)),
        "🏷️ Process": f"PID {os.getpid()}",
    }
    for name, value in fields.items():
        embed.add_field(name=name, value=value)
    if ver.commit:
        when = (
            f" • {discord.utils.format_dt(ver.committed.astimezone(), 'R')}"
            if ver.committed
            else ""
        )
        embed.add_field(
            name="🔖 Version",
            value=f"`{ver.commit}` on `{ver.branch}`{when}\n"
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
        "📝 Patch notes": f"{data.patch_notes:,}",
        "📜 Messages logged": f"{data.messages_logged:,}",
        "📉 Downtime": f"{format_uptime(data.downtime)} over {data.downtimes:,} "
        "outages",
    }
    for name, value in fields.items():
        embed.add_field(name=name, value=value)
    rows = " • ".join(f"{name} {count:,}" for name, count in data.tables.items())
    embed.add_field(
        name=f"📋 Rows in {len(data.tables)} tables",
        value=embeds.clip(rows or "–", 1024),
        inline=False,
    )
    return embed


def commands_embed(bot, groups: dict[str, list]) -> discord.Embed:
    embed = _header(bot, "Commands")
    uses: Counter = getattr(bot, "command_uses", Counter())
    errors = getattr(bot, "command_errors", 0)
    total = sum(len(cmds) for cmds in groups.values())
    ran = sum(uses.values())
    embed.add_field(name="⌨️ Commands", value=f"{total} in {len(groups)} features")
    embed.add_field(name="▶️ Run since start", value=f"{ran:,}")
    embed.add_field(
        name="❌ Errors since start",
        value=f"{errors:,}" + (f" ({errors / ran * 100:.1f}%)" if ran else ""),
    )
    top = uses.most_common(10)
    embed.add_field(
        name="🔥 Most used since start",
        value="\n".join(f"`/{name}` • {count:,}" for name, count in top)
        or "Nothing yet.",
        inline=False,
    )
    embed.add_field(
        name="🧩 By feature",
        value=embeds.clip(
            "\n".join(f"**{feature}** {len(cmds)}" for feature, cmds in groups.items()),
            1024,
        ),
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


TABS = {
    "overview": ("Overview", Icon.STATS),
    "system": ("System", "💻"),
    "data": ("Data", "🗄️"),
    "commands": ("Commands", "⌨️"),
}


class BotStatsView(discord.ui.View):
    """The four tabs; the embeds are built when the command runs."""

    def __init__(self, owner_id: int, pages: dict[str, discord.Embed]) -> None:
        super().__init__(timeout=180)
        self.owner_id = owner_id
        self.pages = pages
        self.tab = "overview"
        self.message: discord.Message | None = None
        self._build()

    def embed(self) -> discord.Embed:
        return self.pages[self.tab]

    def _build(self) -> None:
        self.clear_items()
        for key, (label, emoji) in TABS.items():
            button = discord.ui.Button(
                label=label,
                emoji=emoji,
                style=discord.ButtonStyle.primary
                if key == self.tab
                else discord.ButtonStyle.secondary,
            )
            button.callback = self._open(key)
            self.add_item(button)

    def _open(self, key: str):
        async def open_tab(interaction: discord.Interaction) -> None:
            self.tab = key
            self._build()
            await interaction.response.edit_message(embed=self.embed(), view=self)

        return open_tab

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            embed=embeds.error_embed(
                "These buttons aren't yours. Run `/bot-stats` to open your own."
            ),
            ephemeral=True,
        )
        return False

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass
