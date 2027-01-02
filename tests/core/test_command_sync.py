"""Startup syncs slash commands only when their shape changed."""

import discord
import pytest
from discord import app_commands

from butterbot.core import command_sync
from butterbot.core.command_sync import fingerprint, sync_changed, sync_global

GUILD = discord.Object(42)


@pytest.fixture
def tree(monkeypatch):
    tree = app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))
    tree.calls = []

    async def fake_sync(*, guild=None):
        tree.calls.append(None if guild is None else guild.id)
        return []

    async def fake_global(tree):
        await fake_sync()
        return 0

    monkeypatch.setattr(tree, "sync", fake_sync)
    monkeypatch.setattr(command_sync, "sync_global", fake_global)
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


async def test_the_global_sync_keeps_the_activitys_launch_command():
    """Discord refuses a global sync without the Activity's Launch command
    (type 4), which discord.py doesn't know: it goes back as Discord has it."""
    client = discord.Client(intents=discord.Intents.none())
    tree = app_commands.CommandTree(client)
    add_roll(tree, int)
    client._connection.application_id = 7
    launch = {"id": "9", "name": "launch", "type": 4, "handler": 2}
    sent = []

    class Http:
        async def get_global_commands(self, app_id):
            return [launch, {"id": "8", "name": "old", "type": 1}]

        async def bulk_upsert_global_commands(self, app_id, payload):
            sent.append((app_id, payload))
            return payload

    tree._http = Http()
    assert await sync_global(tree) == 1  # the bot's own commands
    [(app_id, payload)] = sent
    assert app_id == 7
    assert [c["name"] for c in payload] == ["roll", "launch"]  # "old" goes
    assert payload[-1] == launch
