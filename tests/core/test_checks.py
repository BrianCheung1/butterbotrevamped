"""The bot's owners: the Developer Portal app's owner plus OWNER_ID; DEV_GUILD_ID
is required."""

from types import SimpleNamespace

import discord
import pytest

from butterbot.core import checks


def member(user_id, role):
    return SimpleNamespace(id=user_id, role=role)


@pytest.fixture(autouse=True)
def no_owner_id(monkeypatch):
    monkeypatch.delenv("OWNER_ID", raising=False)


def test_the_app_owner_is_the_bot_owner():
    app = SimpleNamespace(team=None, owner=SimpleNamespace(id=42))
    assert checks.owners(app) == {42}


@pytest.mark.parametrize("value", ["7", " 7 "])
def test_owner_id_adds_an_owner_beside_the_app_owner(monkeypatch, value):
    monkeypatch.setenv("OWNER_ID", value)
    app = SimpleNamespace(team=None, owner=SimpleNamespace(id=42))
    assert checks.owners(app) == {7, 42}
    assert checks.owners(None) == {7}


@pytest.mark.parametrize("value", ["", "abc"])
def test_a_blank_or_bad_owner_id_is_ignored(monkeypatch, value):
    monkeypatch.setenv("OWNER_ID", value)
    app = SimpleNamespace(team=None, owner=SimpleNamespace(id=42))
    assert checks.owners(app) == {42}


def test_a_teams_admins_and_developers_are_owners_but_not_read_only_members():
    roles = discord.TeamMemberRole
    team = SimpleNamespace(
        members=[
            member(1, roles.admin),
            member(2, roles.developer),
            member(3, roles.read_only),
        ]
    )
    app = SimpleNamespace(team=team, owner=SimpleNamespace(id=99))
    assert checks.owners(app) == {1, 2}


def test_nobody_is_owner_before_login():
    assert checks.owners(None) == set()
    assert not checks.is_owner(1, SimpleNamespace(owner_ids=None))
    assert checks.is_owner(1, SimpleNamespace(owner_ids={1}))


@pytest.mark.parametrize("value", ["", "abc"])
def test_a_missing_dev_guild_id_says_what_to_set(monkeypatch, value):
    monkeypatch.setenv("DEV_GUILD_ID", value)
    with pytest.raises(RuntimeError, match="DEV_GUILD_ID is missing"):
        checks._dev_guild()


def test_main_imports_checks_only_after_loading_env():
    """checks reads DEV_GUILD_ID on import: a top-level import in main.py runs
    before load_dotenv() and stops the bot at startup."""
    import ast
    from pathlib import Path

    tree = ast.parse(Path("main.py").read_text())
    top = [
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    ]
    names = [
        f"{node.module}.{alias.name}"
        for node in tree.body
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    ]
    assert "butterbot.core.checks" not in top
    assert "butterbot.core.checks" not in names
