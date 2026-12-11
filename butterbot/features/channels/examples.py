"""Example notifications: what each channel type posts, built with the same
code as the real posts but with made-up details. Shown when a channel is
connected, and from the panel's Examples button.
"""

import logging
from datetime import UTC, datetime, timedelta

import discord

from butterbot.features.channels.rules import channel_type


def _mark(embed: discord.Embed, name: str) -> discord.Embed:
    embed.set_footer(text=f"📋 Example {name} notification")
    return embed


def _patch_notes() -> list[discord.Embed]:
    from butterbot.features.patchnotes.repository import Note
    from butterbot.features.patchnotes.views import announcement_embed

    note = Note(
        number=42,
        id=0,
        author_name="Butterbot",
        changes="New /lottery: buy tickets for a nightly jackpot;"
        "Every /daily saves you a free lottery ticket",
        image_url=None,
        created=datetime.now(UTC),
    )
    return [announcement_embed(note)]


async def _leaderboards(bot, guild) -> list[discord.Embed]:
    from butterbot.features.lottery.repository import Draw
    from butterbot.features.lottery.service import DrawResult
    from butterbot.features.lottery.views import draw_embed

    found = []
    board = bot.get_cog("Leaderboard") if bot is not None else None
    if board is not None:
        from butterbot.features.stats.views import OVERVIEW

        view = await board._board(OVERVIEW, guild, timeout=1)  # today's real boards
        view.stop()
        found.append(view.generate_embed())
    draw = Draw(
        "2026-12-10",
        jackpot=185_000,
        winners=(),
        tickets=214,
        players=9,
        drawn_at=datetime.now(UTC),
    )
    found.append(draw_embed(DrawResult(draw, jackpot_now=185_000)))
    return found


def _interest() -> list[discord.Embed]:
    from butterbot.features.economy.views import interest_embed

    return [interest_embed(12)]


def _mod_log(guild) -> list[discord.Embed]:
    from butterbot.features.logs.views import member_joined

    if guild is None or guild.me is None:
        return []
    return [member_joined(guild.me)]


def _error_log() -> list[discord.Embed]:
    from butterbot.features.errorlog.report import Report, report_embed

    try:
        raise ValueError("Example: the amount couldn't be read")
    except ValueError:
        import sys

        exc_info = sys.exc_info()
    record = logging.LogRecord(
        "Gambling", logging.ERROR, __file__, 1, "Command failed", None, exc_info
    )
    record.command = "/slots"
    record.user = "@someone"
    record.where = "#general"
    record.options = "bet: 5k"
    return [report_embed(Report(record))]


def _crash_log(guild) -> list[discord.Embed]:
    from butterbot.core.uptime import LastRun
    from butterbot.features.errorlog.report import Change, startup_embed

    now = datetime.now(UTC)
    return [
        startup_embed(
            LastRun(last_seen=now - timedelta(minutes=1), clean=True),
            now,
            version="a1b2c3d Merge pull request #39",
            servers=1,
            changes=[Change("Daily streaks now break after a missed day", 39)],
            repo_url="https://github.com/BrianCheung1/butterbotrevamped",
        )
    ]


def _backups() -> list[discord.Embed]:
    from butterbot.features.backups.rules import Snapshot
    from butterbot.features.backups.views import backup_embed

    snap = Snapshot(b"0" * 480_000, 1_950_000, 7, datetime.now(UTC))
    return [backup_embed(snap)]


async def example_embeds(key: str, bot=None, guild=None) -> list[discord.Embed]:
    """Example posts for a channel type, each marked as an example."""
    if key == "patchnotes_channel_id":
        found = _patch_notes()
    elif key == "leaderboard_announcements_channel_id":
        found = await _leaderboards(bot, guild)
    elif key == "interest_channel_id":
        found = _interest()
    elif key == "mod_log_channel_id":
        found = _mod_log(guild)
    elif key == "error_log_channel_id":
        found = _error_log()
    elif key == "crash_log_channel_id":
        found = _crash_log(guild)
    elif key == "backups_channel_id":
        found = _backups()  # the real post also has the .db.gz file
    else:
        found = []
    name = channel_type(key).name
    return [_mark(e, name) for e in found]
