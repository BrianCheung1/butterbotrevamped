"""What a backup post looks like."""

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color
from butterbot.features.backups.rules import MAX_PARTS, MAX_UPLOAD, Snapshot, size_text

RESTORE = "To restore: see “If the server dies” in deploy/README.md"


def backup_embed(snap: Snapshot, reason: str = "Nightly backup") -> discord.Embed:
    embed = embeds.make(
        "🗄️ Database backup",
        description=f"{reason} • {embeds.full(snap.made_at)}",
        color=Color.SUCCESS,
    )
    embed.add_field(name="👥 Players", value=f"{snap.players:,}")
    embed.add_field(
        name="📦 Size",
        value=f"{size_text(snap.size)} (from {size_text(snap.raw_size)})",
    )
    embed.add_field(name="✅ Check", value="Integrity check passed")
    if snap.part_count > 1:
        name = snap.filename()
        embed.add_field(
            name=f"🧩 {snap.part_count} parts",
            value=(
                f"Download every `{name}.0…` file below, then join them: "
                f"`cat {name}.0* > {name}` (on Windows, 7-Zip opens the `.001` "
                "file as one)."
            ),
            inline=False,
        )
    embed.set_footer(text=RESTORE)
    return embed


def too_big_embed(snap: Snapshot) -> discord.Embed:
    embed = embeds.make(
        "⚠️ Backup too big to post",
        description=(
            f"Tonight's backup is {size_text(snap.size)} compressed, more than "
            f"{MAX_PARTS} files of Discord's {size_text(MAX_UPLOAD)} limit, so it "
            "wasn't posted. "
            "The server still keeps its own daily copies; it's time to move "
            "backups somewhere bigger."
        ),
        color=Color.WARNING,
    )
    embed.add_field(name="👥 Players", value=f"{snap.players:,}")
    return embed
