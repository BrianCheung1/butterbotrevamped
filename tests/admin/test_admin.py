import sqlite3

from discord import app_commands

from butterbot.core.extensions import discover, features, module_name
from butterbot.features.admin.events import error_message


def test_module_name():
    assert module_name("economy") == "butterbot.features.economy.cog"
    assert module_name("movies.movies") == "cogs.movies.movies"
    assert module_name("butterbot.features.x.cog") == "butterbot.features.x.cog"


def test_discover_finds_the_new_features():
    names = discover()
    for feature in ("admin", "channels", "emotes", "info", "logs", "moderation"):
        assert feature in features()
        assert f"butterbot.features.{feature}.cog" in names
    assert not any(n.startswith("cogs.development") for n in names)


def test_error_messages_hide_details():
    assert "permission" in error_message(app_commands.CheckFailure())
    busy = app_commands.CommandInvokeError.__new__(app_commands.CommandInvokeError)
    busy.original = sqlite3.OperationalError("database is locked")
    assert "busy" in error_message(busy)
    assert "secret" not in error_message(RuntimeError("secret"))
