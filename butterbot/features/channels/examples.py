"""Example notifications: what each channel type posts, built with the same
code as the real posts but with made-up details. Shown when a channel is
connected, and from the panel's Examples button.
"""

import logging
from datetime import timedelta

import discord

from butterbot.core.clock import utcnow
from butterbot.features.channels.rules import channel_type

Example = discord.Embed | discord.ui.LayoutView  # a V2 card, or an embed


def _mark(post: Example, name: str) -> Example:
    note = f"📋 Example {name} notification"
    if isinstance(post, discord.ui.LayoutView):
        post.add_item(discord.ui.TextDisplay(f"-# {note}"))
    else:
        post.set_footer(text=note)
    return post


def _patch_notes() -> list[Example]:
    from butterbot.core.changelog import Release
    from butterbot.features.patchnotes.views import release_card

    release = Release(
        "1.18.0",
        utcnow().date(),
        {
            "New": ["🎟️ `/lottery`: buy tickets for a nightly jackpot."],
            "Fixed": ["🔇 `/mute` works again."],
        },
    )
    return [release_card(release)]


async def _leaderboards(bot, guild) -> list[Example]:
    from butterbot.features.lottery.repository import Draw
    from butterbot.features.lottery.service import DrawResult
    from butterbot.features.lottery.views import draw_card

    found = []
    board = bot.get_cog("Leaderboard") if bot is not None else None
    if board is not None:
        from butterbot.features.stats.views import OVERVIEW

        found.append(await board._lasting_page(guild, OVERVIEW, 0))  # today's
    draw = Draw(
        "2026-12-10",
        jackpot=185_000,
        winners=(),
        tickets=214,
        players=9,
        drawn_at=utcnow(),
    )
    found.append(draw_card(DrawResult(draw, jackpot_now=185_000)))
    return found


def _interest() -> list[Example]:
    from butterbot.features.economy.repository import InterestPaid
    from butterbot.features.economy.views import interest_card

    return [interest_card(InterestPaid(12, 48_210, None, 9_500))]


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

    now = utcnow()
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


def _servers(guild) -> list[discord.Embed]:
    """A made-up server joining (not this one: it's already here)."""
    from types import SimpleNamespace

    from butterbot.features.channels.welcome import server_note

    owner = getattr(guild, "owner_id", None)
    other = SimpleNamespace(name="Pizza Friends", id=1, member_count=42, owner_id=owner)
    return [server_note(other, joined=True, servers=4, added_by=owner)]


def _backups() -> list[discord.Embed]:
    from butterbot.features.backups.rules import Snapshot
    from butterbot.features.backups.views import backup_embed

    counts = {
        "players": 7,
        "servers": 1,
        "money": 84_200,
        "valorant_players": 12,
        "valorant_games": 940,
        "tft_players": 3,
        "tft_games": 40,
        "movies": 5,
        "bets": 2,
        "lottery_tickets": 9,
        "ledger": 310,
    }
    snap = Snapshot(
        b"0" * 480_000, 1_950_000, utcnow(), counts,
        [("valorant_rounds", 1_200_000), ("valorant_games", 600_000)],
    )  # fmt: skip
    return [backup_embed(snap)]


async def example_posts(key: str, bot=None, guild=None) -> list[Example]:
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
    elif key == "servers_channel_id":
        found = _servers(guild)
    else:
        found = []
    name = channel_type(key).name
    return [_mark(e, name) for e in found]
