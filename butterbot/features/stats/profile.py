"""The /profile card: who someone is, their money, progress and bragging rights,
in one public V2 card. The details stay in /stats, /balance and /leaderboard."""

from dataclasses import dataclass, field

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Color, Icon, money
from butterbot.features.economy import titles
from butterbot.features.economy.service import Profile
from butterbot.features.riot.rules import Link
from butterbot.features.riot.views import link_lines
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
    riot: Link | None = field(default=None)  # their linked Riot account (/link)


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
            row = next(r for r in rows if r["user_id"] == user_id)
            found.append((key, rank, row))
    return sorted(found, key=lambda p: p[1])


def _account(user: discord.abc.User) -> str:
    lines = [user.mention]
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
        bar = embeds.progress_bar(*level_progress(level, xp))
        lines.append(
            f"{emoji} {name} **Level {level}** `{bar}` of the way to {level + 1}"
        )
    return "\n".join(lines)


def _titles(owned: set[str], shown: str | None) -> str:
    have = [t for t in titles.TITLES.values() if t.key in owned]
    if not have:
        return "None yet: buy one in `/shop`."
    showing = titles.title(shown)
    head = (
        f"Showing **{showing.label}**" if showing else "None shown (`/equip` → Title)"
    )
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
        f"{rank_label(rank)} {BOARD_CHOICES[key][0]} • {board_value(key, row)}"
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


def _money(profile: Profile) -> str:
    best = f" (best {profile.best})" if profile.best > profile.streak else ""
    return (
        f"Wallet **{money(profile.wallet)}** • "
        f"Bank **{money(profile.bank.balance)}** (level {profile.bank.level})\n"
        f"Net worth **{money(profile.net_worth)}**\n"
        f"{Icon.STREAK} Daily streak **{embeds.plural(profile.streak, 'day')}**{best}"
    )


def profile_card(
    user: discord.abc.User, data: ProfileData, in_server: bool
) -> discord.ui.Container:
    """The whole profile: a heading with the avatar beside it, then a block
    per topic, the details commands in grey at the bottom."""
    shown = titles.title(data.money.title)
    color = getattr(user, "color", None)
    head = f"## 👤 {user.display_name}" + (f" • {shown.label}" if shown else "")
    items: list[discord.ui.Item] = [
        layout.top(
            f"{head}\n{_account(user)}",
            user.display_avatar.url,
            f"{user.display_name}'s avatar",
        ),
        layout.divider(),
        layout.text(f"**{Icon.WALLET} Money**\n{_money(data.money)}"),
        layout.text(f"**⚒️ Work**\n{_work(data.work)}"),
        layout.text(
            "**🏆 Leaderboards**\n"
            + _leaderboards(placings(data.boards, user.id), in_server)
        ),
        layout.text(f"**🏷️ Titles**\n{_titles(data.titles_owned, data.money.title)}"),
    ]
    if data.riot is not None:
        items.append(layout.text(f"**🎮 Riot account**\n{link_lines(data.riot)}"))
    if roles := _roles(getattr(user, "roles", [])):  # only a server member has them
        items.append(layout.text(f"**{roles[0]}**\n{roles[1]}"))
    items.append(
        layout.small(
            "Details: /stats • /balance" + (" • /leaderboard" if in_server else "")
        )
    )
    return layout.card(*items, color=color if color and color.value else Color.INFO)
