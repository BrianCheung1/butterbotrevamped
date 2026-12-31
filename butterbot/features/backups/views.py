"""What a backup post looks like."""

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color, money, plural
from butterbot.features.backups.rules import (
    MAX_PARTS,
    MAX_UPLOAD,
    Snapshot,
    change,
    size_text,
)

RESTORE = "To restore: see “If the server dies” in deploy/README.md"


# The overview: (field name, [(count key, what it counts)]).
OVERVIEW = (
    ("👥 People", [("players", "player"), ("servers", "server")]),
    ("🎯 Valorant", [("valorant_players", "player"), ("valorant_games", "game")]),
    ("♟️ TFT", [("tft_players", "player"), ("tft_games", "game")]),
    ("🎲 Extras", [("movies", "movie"), ("bets", "bet"),
                   ("lottery_tickets", "lottery ticket")]),
    ("🧾 Money ledger", [("ledger", "entry")]),
)  # fmt: skip
PLURALS = {"entry": "entries"}


def _counted(snap: Snapshot, before: dict | None, key: str, word: str) -> str:
    n = snap.counts[key]
    return plural(n, word, PLURALS.get(word, f"{word}s")) + change(
        key, snap.counts, before
    )


def add_overview(embed: discord.Embed, snap: Snapshot, before: dict | None) -> None:
    """What's in the backup, each count with its change since the last one."""
    for name, parts in OVERVIEW:
        shown = [_counted(snap, before, k, w) for k, w in parts if k in snap.counts]
        if shown:
            embed.add_field(name=name, value=" • ".join(shown))
    if "money" in snap.counts:
        moved = snap.counts["money"] - (before or {}).get("money", snap.counts["money"])
        embed.add_field(
            name="💰 Money (wallets + banks)",
            value=money(snap.counts["money"])
            + (f" ({'+' if moved > 0 else '-'}{money(abs(moved))})" if moved else ""),
        )
    if snap.largest:
        embed.add_field(
            name="🗂️ Biggest tables",
            value="\n".join(f"`{t}` {size_text(size)}" for t, size in snap.largest),
            inline=False,
        )


def backup_embed(
    snap: Snapshot,
    reason: str = "Backup every 6 hours",
    before: dict | None = None,
    limit: int | None = None,
) -> discord.Embed:
    """`before`: the last backup's counts, for the changes since; `limit`:
    the part size it's posted in."""
    parts = snap.part_count(limit)
    embed = embeds.make(
        "🗄️ Database backup",
        description=f"{reason} • {embeds.full(snap.made_at)}"
        + ("\n-# Changes in brackets are since the last backup" if before else ""),
        color=Color.SUCCESS,
    )
    add_overview(embed, snap, before)
    embed.add_field(
        name="📦 Size",
        value=f"{size_text(snap.size)} (from {size_text(snap.raw_size)}) • "
        f"{parts} of the {MAX_PARTS} files the bot posts at most",
    )
    embed.add_field(name="✅ Check", value="Integrity check passed")
    if parts > 1:
        name = snap.filename()
        embed.add_field(
            name=f"🧩 {parts} parts",
            value=(
                f"Download every `{name}.0…` file below, then join them: "
                f"`cat {name}.0* > {name}` (on Windows, 7-Zip opens the `.001` "
                "file as one)."
            ),
            inline=False,
        )
    embed.set_footer(text=RESTORE)
    return embed


def too_big_embed(snap: Snapshot, before: dict | None = None) -> discord.Embed:
    embed = embeds.make(
        "⚠️ Backup too big to post",
        description=(
            f"This backup is {size_text(snap.size)} compressed, more than "
            f"{MAX_PARTS} files of Discord's {size_text(MAX_UPLOAD)} limit, so it "
            "wasn't posted. "
            "The server still keeps its own daily copies; it's time to move "
            "backups somewhere bigger."
        ),
        color=Color.WARNING,
    )
    add_overview(embed, snap, before)
    return embed
