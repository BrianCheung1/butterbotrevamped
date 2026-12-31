"""The command counter and the error handler every slash command goes through."""

import sqlite3
from collections import Counter
from types import SimpleNamespace

import discord
import pytest
from discord.app_commands import CheckFailure, CommandInvokeError

from butterbot.features.admin.events import CommandEvents, where
from tests.fakes import FakeBot, FakeInteraction, http_error


@pytest.fixture
def events(db):
    bot = FakeBot(db)
    bot.tree = SimpleNamespace()
    bot.command_uses = Counter()
    bot.command_errors = 0
    return CommandEvents(bot)


def command(name="slots", **data) -> FakeInteraction:
    i = FakeInteraction()
    i.type = discord.InteractionType.application_command
    i.command = SimpleNamespace(qualified_name=name)
    i.data = {"name": name, **data}
    return i


def failed(name="slots") -> Exception:
    return CommandInvokeError(SimpleNamespace(name=name), RuntimeError("secret"))


async def test_every_command_is_counted_and_never_blocked(events):
    i = command("valorant", options=[{"type": 1, "name": "stats"}])
    assert await events.bot.tree.interaction_check(i) is True
    assert events.bot.command_uses == Counter({"valorant stats": 1})
    totals = await events.bot.command_usage.totals()
    assert (totals.uses, totals.top) == (1, [("valorant stats", 1, 0)])


async def test_buttons_arent_counted(events):
    i = FakeInteraction()
    i.type = discord.InteractionType.component
    assert await events._count_use(i)
    assert not events.bot.command_uses


async def test_a_failed_command_gets_a_private_card_without_details(events):
    i = command(options=[{"name": "amount", "value": "5k"}])
    await events.bot.tree.on_error(i, failed())
    [reply] = i.sent
    assert reply["ephemeral"] and "secret" not in reply["embed"].description
    assert reply["embed"].title.endswith("Something went wrong")
    assert events.bot.command_errors == 1
    assert (await events.bot.command_usage.totals()).errors == 1


async def test_a_refusal_is_answered_too(events):
    i = command()
    await events.on_app_command_error(i, CheckFailure())
    assert "permission" in i.sent[0]["embed"].description
    # The player's refusal, not the bot's failure: /bot-stats doesn't count it
    assert events.bot.command_errors == 0
    assert (await events.bot.command_usage.totals()).errors == 0


async def test_an_error_a_cog_already_answered_isnt_answered_or_counted(events):
    i = command()
    i.extras["error_handled"] = True
    await events.on_app_command_error(i, failed())
    assert i.sent == [] and events.bot.command_errors == 0  # a refusal


async def test_a_broken_database_is_reported(events, caplog):
    i = command()
    error = CommandInvokeError(SimpleNamespace(name="x"), sqlite3.DatabaseError("x"))
    await events.on_app_command_error(i, error)
    assert "serious database error" in i.sent[0]["embed"].description
    assert any(r.levelname == "CRITICAL" for r in caplog.records)


async def test_an_expired_interaction_doesnt_raise(events):
    i = command()

    async def expired(**kwargs):
        raise http_error("gone", 404)

    i.response.send_message = expired
    await events.on_app_command_error(i, failed())


async def test_counting_never_gets_in_the_way(events, monkeypatch):
    async def broken(name):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(events.bot.command_usage, "record_use", broken)
    assert await events._count_use(command())


async def test_unloading_stops_counting(events):
    await events.cog_unload()
    assert "interaction_check" not in vars(events.bot.tree)


def test_where_names_the_server_and_channel():
    i = FakeInteraction()
    assert where(i).startswith("[DMs][")
    i.guild = SimpleNamespace(name="Nostromo")
    i.channel = SimpleNamespace(name="general")
    assert where(i).startswith("[Nostromo][#general][")


# ---------------- Buttons, menus and forms ----------------


async def test_a_failed_click_is_logged_counted_and_answered(events, caplog):
    await events.cog_load()
    view = discord.ui.View()
    button = discord.ui.Button(label="Refresh")
    i = FakeInteraction()
    await view.on_error(i, RuntimeError("boom"), button)  # what discord.py calls
    [record] = [r for r in caplog.records if r.levelname == "ERROR"]
    assert record.command == "Refresh on View" and record.exc_info
    assert events.bot.command_errors == 1
    assert i.sent[0]["ephemeral"] and "reported" in i.sent[0]["embed"].description
    await events.cog_unload()
    assert discord.ui.View.on_error is not None


async def test_a_failed_form_is_answered_too(events, caplog):
    await events.cog_load()

    class AskForm(discord.ui.Modal, title="Ask"):
        pass

    i = FakeInteraction()
    await AskForm().on_error(i, sqlite3.DatabaseError("malformed"))
    assert any(
        r.command == "Form AskForm" for r in caplog.records if r.levelname == "ERROR"
    )
    assert any(r.levelname == "CRITICAL" for r in caplog.records)
    assert i.sent[0]["ephemeral"]
    await events.cog_unload()
