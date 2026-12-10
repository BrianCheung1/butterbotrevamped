"""Startup syncs slash commands only when their shape changed."""

import discord
import pytest
from discord import app_commands

from butterbot.core.command_sync import fingerprint, sync_changed

GUILD = discord.Object(42)


@pytest.fixture
def tree(monkeypatch):
    tree = app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))
    tree.calls = []

    async def fake_sync(*, guild=None):
        tree.calls.append(None if guild is None else guild.id)
        return []

    monkeypatch.setattr(tree, "sync", fake_sync)
    return tree


def add_roll(tree, kind):
    async def roll(interaction: discord.Interaction, amount: kind = None): ...

    tree.remove_command("roll")
    tree.add_command(app_commands.Command(name="roll", description="d", callback=roll))


async def test_syncs_once_then_only_when_changed(tree, db):
    add_roll(tree, int)

    async def ping(interaction: discord.Interaction): ...

    tree.add_command(
        app_commands.Command(name="ping", description="d", callback=ping), guild=GUILD
    )
    assert await sync_changed(tree, db, [GUILD]) == ["global", "guild:42"]
    assert await sync_changed(tree, db, [GUILD]) == []

    add_roll(tree, str)  # the amount option changes type
    assert await sync_changed(tree, db, [GUILD]) == ["global"]
    assert tree.calls == [None, 42, None]


def test_fingerprint_sees_option_changes(tree):
    add_roll(tree, int)
    before = fingerprint(tree, None)
    add_roll(tree, str)
    assert fingerprint(tree, None) != before
    assert fingerprint(tree, GUILD) != before
