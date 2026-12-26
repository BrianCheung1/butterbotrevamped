"""Mod log embeds: members, mutes, roles and messages."""

from datetime import datetime

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color, clip, make


def member_joined(member: discord.Member) -> discord.Embed:
    embed = make(
        "📥 Member joined",
        description=f"{member.mention} (`{member.id}`) joined the server.",
        color=Color.SUCCESS,
        user=member,
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(
        name="Account created",
        value=embeds.relative(member.created_at),
    )
    embed.add_field(name="Members", value=f"{member.guild.member_count:,}")
    return embed


def member_left(member: discord.Member) -> discord.Embed:
    return make(
        "📤 Member left",
        description=f"{member.mention} (`{member.id}`) left or was removed.",
        color=Color.FAILURE,
        user=member,
    )


def member_banned(user: discord.abc.User) -> discord.Embed:
    return make(
        "🔨 Member banned",
        description=f"{user.mention} (`{user.id}`) was banned.",
        color=Color.FAILURE,
        user=user,
    )


def member_unbanned(user: discord.abc.User) -> discord.Embed:
    return make(
        "🛡️ Member unbanned",
        description=f"{user.mention} (`{user.id}`) was unbanned.",
        color=Color.SUCCESS,
        user=user,
    )


NO_AUDIT_LOG = "Unknown: give me **View Audit Log** to see who"


def _who_and_why(
    embed: discord.Embed, moderator: discord.abc.User | None, reason: str | None
) -> discord.Embed:
    embed.add_field(name="By", value=moderator.mention if moderator else NO_AUDIT_LOG)
    embed.add_field(
        name="Reason", value=clip(reason or "No reason given", 500), inline=False
    )
    return embed


def member_muted(
    member: discord.Member,
    until: datetime,
    moderator: discord.abc.User | None,
    reason: str | None,
) -> discord.Embed:
    embed = make(
        "🔇 Member muted",
        description=f"{member.mention} (`{member.id}`) is muted until "
        f"{embeds.when(until)}.",
        color=Color.WARNING,
        user=member,
    )
    return _who_and_why(embed, moderator, reason)


def member_unmuted(
    member: discord.Member, moderator: discord.abc.User | None, reason: str | None
) -> discord.Embed:
    embed = make(
        "🔊 Member unmuted",
        description=f"{member.mention} (`{member.id}`) can talk again.",
        color=Color.SUCCESS,
        user=member,
    )
    return _who_and_why(embed, moderator, reason)


def _role_by(embed: discord.Embed, by: discord.abc.User | None) -> discord.Embed:
    embed.add_field(name="By", value=by.mention if by else NO_AUDIT_LOG)
    return embed


def role_created(role: discord.Role, by: discord.abc.User | None) -> discord.Embed:
    """The mention shows the role's current name: one made in Server Settings
    starts as "new role" and is renamed a moment later."""
    embed = make(
        "➕ Role created",
        description=f"{role.mention} was created.",
        color=Color.SUCCESS,
        footer=f"Role ID: {role.id}",
    )
    embed.add_field(name="Name when created", value=f"`{role.name}`")
    return _role_by(embed, by)


def role_deleted(role: discord.Role, by: discord.abc.User | None) -> discord.Embed:
    embed = make(
        "➖ Role deleted",
        description=f"Role **{role.name}** was deleted.",
        color=Color.FAILURE,
        footer=f"Role ID: {role.id}",
    )
    return _role_by(embed, by)


def role_changes(before: discord.Role, after: discord.Role) -> list[str]:
    """What changed, one line each. Empty if nothing worth logging."""
    changes = []
    if before.name != after.name:
        changes.append(f"**Name:** `{before.name}` → `{after.name}`")
    if before.color != after.color:
        changes.append(f"**Color:** `{before.color}` → `{after.color}`")
    if before.permissions != after.permissions:
        changes.append("**Permissions changed**")
    if before.mentionable != after.mentionable:
        changes.append(
            f"**Mentionable:** `{before.mentionable}` → `{after.mentionable}`"
        )
    if before.hoist != after.hoist:
        changes.append(f"**Displayed separately:** `{before.hoist}` → `{after.hoist}`")
    return changes


def role_updated(
    after: discord.Role, changes: list[str], by: discord.abc.User | None
) -> discord.Embed:
    embed = make(
        "✏️ Role updated",
        description=f"{after.mention} was updated.",
        color=Color.WARNING,
        footer=f"Role ID: {after.id}",
    )
    embed.add_field(name="Changes", value=clip("\n".join(changes)), inline=False)
    return _role_by(embed, by)


def message_edited(before: discord.Message, after: discord.Message) -> discord.Embed:
    embed = make(
        "📝 Message edited",
        description=f"{before.author.mention} in {before.channel.mention}",
        color=Color.WARNING,
        user=before.author,
        footer=f"User ID: {before.author.id}",
    )
    embed.add_field(
        name="Before", value=clip(before.content or "*No content*"), inline=False
    )
    embed.add_field(
        name="After", value=clip(after.content or "*No content*"), inline=False
    )
    return embed


def jump_to(url: str) -> discord.ui.View:
    """A Jump to message button under a log entry (a link: nothing to answer,
    so it works for good)."""
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="Jump to message", url=url))
    return view


def message_deleted(
    message: discord.Message, content: str, attachments: list[str]
) -> discord.Embed:
    embed = make(
        "🗑️ Message deleted",
        description=f"{message.author.mention} in {message.channel.mention}",
        color=Color.FAILURE,
        user=message.author,
        footer=f"User ID: {message.author.id}",
    )
    embed.add_field(name="Content", value=clip(content or "*No content*"), inline=False)
    if attachments:
        embed.add_field(
            name=f"📎 Attachments ({len(attachments)})",
            value=clip("\n".join(attachments)),
            inline=False,
        )
    return embed


def console_line(message: discord.Message, now: str) -> str:
    """The line printed to the log file for each message."""
    where = f"[{message.guild.name}][#{message.channel}]" if message.guild else "[DM]"
    text = message.content.strip() or " ".join(
        [a.url for a in message.attachments]
        + [f"[Sticker: {s.name}]" for s in message.stickers]
    )
    return f"{where}[{now}] {message.author.display_name}: {text}"
