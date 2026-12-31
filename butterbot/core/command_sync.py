"""Sync slash commands with Discord at startup, only when they changed.

Discord keeps its own copy of each command's options. Until it's updated, it
sends what the old version asked for (e.g. a number where the bot now reads
text). The last synced shape is stored per scope, so a start with unchanged
commands makes no sync call.
"""

import hashlib
import json

import discord
from discord import app_commands

from butterbot.core.database import DatabaseManager


def fingerprint(tree: app_commands.CommandTree, guild: discord.Object | None) -> str:
    """A hash of every command's name, options and settings in one scope."""
    commands = sorted(
        (c.to_dict(tree) for c in tree.get_commands(guild=guild)),
        key=lambda c: (c.get("type", 1), c["name"]),
    )
    payload = json.dumps(commands, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def scope_key(guild: discord.Object | None) -> str:
    return "global" if guild is None else f"guild:{guild.id}"


async def sync_changed(
    tree: app_commands.CommandTree,
    db: DatabaseManager,
    guilds: list[discord.Object],
) -> list[str]:
    """Sync each scope (global, then each guild) whose commands changed since
    the last sync. Returns the scopes synced."""
    synced = []
    for guild in [None, *guilds]:
        key, new = scope_key(guild), fingerprint(tree, guild)
        async with db.connection.execute(
            "SELECT hash FROM command_sync WHERE scope = ?", (key,)
        ) as cursor:
            row = await cursor.fetchone()
        if row is not None and row[0] == new:
            continue
        await tree.sync(guild=guild)
        # In a transaction like every write: a bare write on the shared
        # connection opens one Python never closes until commit(), and a job
        # starting its own meanwhile fails ("cannot start a transaction
        # within a transaction") or has its rows folded into this one.
        async with db.transaction():
            await db.connection.execute(
                "INSERT INTO command_sync (scope, hash) VALUES (?, ?) "
                "ON CONFLICT (scope) DO UPDATE SET hash = excluded.hash",
                (key, new),
            )
        synced.append(key)
    return synced
