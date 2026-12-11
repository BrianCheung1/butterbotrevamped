"""The /profile card: who someone is, their money, progress and bragging rights,
in one public embed. The details stay in /stats, /balance and /leaderboard."""

from dataclasses import dataclass

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color, Icon, money
from butterbot.features.economy import titles
from butterbot.features.economy.service import Profile
from butterbot.features.stats.views import (
    BOARD_CHOICES,
    WORK,
    board_value,
    rank_label,
    rank_of,
)
from butterbot.features.work.rules import level_progress

TOP = 10  # a leaderboard placing counts from here up
MAX_ROLES = 20


@dataclass
class ProfileData:
    money: Profile
    work: dict  # the user_work_stats row
    titles_owned: set[str]
    boards: dict[str, list[dict]]  # every leaderboard, as /leaderboard ranks it


def placings(
    boards: dict[str, list[dict]], user_id: int, top: int = TOP
) -> list[tuple[str, int, dict]]:
    """(board, rank, row) for each board the user is in the top `top` of,
    best rank first."""
    found = []
    for key in BOARD_CHOICES:
        rows = boards.get(key, [])
        rank = rank_of(rows, user_id)
        if rank is not None and rank <= top:
            found.append((key, rank, rows[rank - 1]))
    return sorted(found, key=lambda p: p[1])


def _account(user: discord.abc.User) -> str:
    lines = [f"{user.mention} • `{user.id}`"]
    if created := getattr(user, "created_at", None):
        lines.append(
            f"Joined Discord {embeds.date(created)} ({embeds.relative(created)})"
        )
    if joined := getattr(user, "joined_at", None):
        lines.append(
            f"Joined this server {embeds.date(joined)} ({embeds.relative(joined)})"
        )
    if since := getattr(user, "premium_since", None):
        lines.append(f"💎 Boosting since {embeds.date(since)}")
    return "\n".join(lines)


def _work(stats: dict) -> str:
    lines = []
    for emoji, name, key, _ in WORK:
        level, xp = stats.get(f"{key}_level", 1), stats.get(f"{key}_xp", 0)
        lines.append(
            f"{emoji} {name} **Level {level}**\n"
            f"`{embeds.progress_bar(*level_progress(level, xp))}`"
        )
    return "\n".join(lines)


def _titles(owned: set[str], shown: str | None) -> str:
    have = [t for t in titles.TITLES.values() if t.key in owned]
    if not have:
        return "None yet: buy one in `/shop`."
    showing = titles.title(shown)
    head = f"Showing **{showing.label}**" if showing else "None shown (`/title`)"
    return f"{head}\nOwns {len(have)}/{len(titles.TITLES)}: " + " ".join(
        t.emoji for t in have
    )


def _leaderboards(found: list[tuple[str, int, dict]], in_server: bool) -> str:
    if not found:
        # /leaderboard only works in a server the bot is in.
        return f"Not in a top {TOP} yet." + (
            " See `/leaderboard`." if in_server else ""
        )
    lines = [
        f"{rank_label(rank)} {BOARD_CHOICES[key][0]} — {board_value(key, row)}"
        for key, rank, row in found
    ]
    return "\n".join(lines) + ("" if in_server else "\n-# Across every server")


def _roles(member_roles: list[discord.Role]) -> tuple[str, str] | None:
    """('Roles (N)', mentions, highest first), or None for no roles. A
    member's roles come lowest first, with @everyone at the bottom."""
    roles = [r for r in reversed(member_roles) if not r.is_default()]
    if not roles:
        return None
    shown = " ".join(r.mention for r in roles[:MAX_ROLES])
    if len(roles) > MAX_ROLES:
        shown += f" +{len(roles) - MAX_ROLES} more"
    return f"🎭 Roles ({len(roles)})", embeds.clip(shown)


def profile_embed(
    user: discord.abc.User, data: ProfileData, in_server: bool
) -> discord.Embed:
    shown = titles.title(data.money.title)
    color = getattr(user, "color", None)
    embed = embeds.make(
        f"👤 {user.display_name}" + (f" • {shown.label}" if shown else ""),
        description=_account(user),
        color=color if color and color.value else Color.INFO,
        footer="Details: /stats • /balance" + (" • /leaderboard" if in_server else ""),
    )
    embed.set_thumbnail(url=user.display_avatar.url)
    profile = data.money
    embed.add_field(
        name=f"{Icon.WALLET} Money",
        value=(
            f"Wallet **{money(profile.wallet)}**\n"
            f"Bank **{money(profile.bank.balance)}** (Level {profile.bank.level})\n"
            f"Net worth **{money(profile.net_worth)}**"
        ),
        inline=True,
    )
    embed.add_field(name="⚒️ Work", value=_work(data.work), inline=True)
    best = f" (best {profile.best})" if profile.best > profile.streak else ""
    embed.add_field(
        name=f"{Icon.STREAK} Daily streak",
        value=f"**{profile.streak}** day(s){best}",
        inline=True,
    )
    embed.add_field(
        name="🏆 Leaderboards",
        value=_leaderboards(placings(data.boards, user.id), in_server),
        inline=False,
    )
    embed.add_field(
        name="🏷️ Titles",
        value=_titles(data.titles_owned, profile.title),
        inline=False,
    )
    if roles := _roles(getattr(user, "roles", [])):  # only a server member has them
        embed.add_field(name=roles[0], value=roles[1], inline=False)
    return embed
