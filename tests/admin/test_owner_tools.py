"""/reload, /sync and /restart, with the bot's extension loading faked."""

from types import SimpleNamespace

import pytest
from discord.ext.commands.errors import ExtensionNotLoaded

from butterbot.features.admin import cog as admin
from butterbot.features.admin.cog import SCOPES, Admin
from tests.fakes import FakeBot, FakeInteraction


class Loader:
    """Stands in for the bot's extension methods: `loaded` names reload,
    others raise ExtensionNotLoaded, and names in `broken` fail."""

    def __init__(self, loaded=(), broken=()) -> None:
        self.loaded, self.broken = set(loaded), set(broken)
        self.calls: list[tuple[str, str]] = []

    async def reload_extension(self, name):
        if name in self.broken:
            raise RuntimeError("syntax error")
        if name not in self.loaded:
            raise ExtensionNotLoaded(name)
        self.calls.append(("reload", name))

    async def load_extension(self, name):
        self.calls.append(("load", name))


@pytest.fixture
def bot(db, monkeypatch):
    bot = FakeBot(db)
    bot.loader = Loader(loaded={"butterbot.features.movies.cog"})
    bot.reload_extension = bot.loader.reload_extension
    bot.load_extension = bot.loader.load_extension
    monkeypatch.setattr(
        admin, "discover", lambda: ["butterbot.features.movies.cog", "x.cog"]
    )
    return bot


async def reload(bot, cog=None) -> dict:
    tools = Admin(bot)
    await tools.reload.callback(tools, i := FakeInteraction(), cog)
    assert i.deferred
    [reply] = i.followups
    assert reply["ephemeral"]
    return reply


async def test_reloading_a_loaded_feature(bot):
    reply = await reload(bot, "movies")
    assert reply["embed"].title.endswith("Reloaded `movies`")
    assert bot.loader.calls == [("reload", "butterbot.features.movies.cog")]


async def test_a_feature_that_wasnt_loaded_is_loaded(bot):
    reply = await reload(bot, "emotes")
    assert reply["embed"].title.endswith("Loaded `emotes`")
    assert bot.loader.calls == [("load", "butterbot.features.emotes.cog")]


async def test_a_feature_that_fails_to_reload_is_refused(bot):
    bot.loader.broken.add("butterbot.features.movies.cog")
    reply = await reload(bot, "movies")
    assert "Could not reload `movies`." in reply["embed"].description


async def test_reloading_everything(bot):
    reply = await reload(bot)
    assert reply["embed"].title.endswith("Reloaded everything")
    assert reply["embed"].description == "2 modules."


async def test_reloading_everything_lists_what_failed(bot):
    bot.loader.broken.add("x.cog")
    reply = await reload(bot)
    assert reply["embed"].title.endswith("Some cogs failed to reload")
    assert "`x.cog`: syntax error" in reply["embed"].description


async def test_autocomplete_lists_features(bot):
    choices = await Admin(bot).cog_autocomplete(FakeInteraction(), "MOV")
    assert [c.value for c in choices] == ["movies"]


@pytest.mark.parametrize("scope, where", [(0, "globally"), (1, "in this server")])
async def test_sync(bot, scope, where, monkeypatch):
    """Through command_sync.sync_scope, which keeps the Activity's Launch
    command on a global sync."""
    from butterbot.core import command_sync

    asked = []

    async def sync_scope(tree, guild):
        asked.append(guild)
        return 3

    monkeypatch.setattr(command_sync, "sync_scope", sync_scope)
    bot.tree = object()
    tools = Admin(bot)
    i = FakeInteraction()
    i.guild = SimpleNamespace(id=1)
    await tools.sync.callback(tools, i, SCOPES[scope])
    assert asked == [None if scope == 0 else i.guild]
    assert i.followups[0]["embed"].title.endswith(f"Synced 3 commands {where}")


async def test_restart_answers_then_closes(bot):
    closed = []

    async def close():
        closed.append(True)

    bot.close = close
    tools = Admin(bot)
    await tools.restart.callback(tools, i := FakeInteraction())
    assert i.sent[0]["ephemeral"] and closed == [True]


async def test_error_test_fails_on_purpose(bot):
    tools = Admin(bot)
    with pytest.raises(RuntimeError, match="test error"):
        await tools.error_test.callback(tools, FakeInteraction())
