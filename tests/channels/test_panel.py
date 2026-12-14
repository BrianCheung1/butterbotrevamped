"""The /notifications panel: toggles, the channel picker and the permission checks."""

from types import SimpleNamespace

import discord
import pytest

from butterbot.features.channels import rules
from butterbot.features.channels.cog import (
    ChannelsPanel,
    fetch_uncached,
    panel_embed,
    problem_with,
)
from butterbot.features.channels.repository import GuildSettingsRepository
from butterbot.features.channels.service import ChannelService
from tests.fakes import FakeInteraction, FakeUser, http_error, press

ALL = discord.Permissions(view_channel=True, send_messages=True, embed_links=True)
EVERYONE, ME = object(), object()


class FakeChannel:
    def __init__(self, id, bot_perms=ALL, public=False):
        self.id, self.mention = id, f"<#{id}>"
        self.bot_perms, self.public = bot_perms, public
        self.sent = []

    async def send(self, **kwargs):
        self.sent.append(kwargs)

    def permissions_for(self, who):
        if who is EVERYONE:
            return discord.Permissions(view_channel=self.public)
        return self.bot_perms


class FakeGuild:
    def __init__(self, *channels):
        self.id, self.me = 1, ME
        self.default_role = EVERYONE
        self.channels = {c.id: c for c in channels}
        for c in channels:
            c.guild = self

        self.archived = {}  # threads Discord has but the cache doesn't

    def get_channel_or_thread(self, channel_id):
        return self.channels.get(channel_id)

    async def fetch_channel(self, channel_id):
        if channel_id in self.archived:
            return self.archived[channel_id]
        raise http_error("gone", 404, discord.NotFound)


def test_missing_permissions_named_as_in_discord():
    assert rules.missing_permissions(ALL) == []
    perms = discord.Permissions(view_channel=True)
    assert rules.missing_permissions(perms) == ["Send Messages", "Embed Links"]
    assert rules.missing_permissions(perms, in_thread=True) == [
        "Send Messages in Threads",
        "Embed Links",
    ]


def test_problem_with_a_channel_the_bot_cant_post_in():
    guild = FakeGuild(FakeChannel(10), FakeChannel(11, discord.Permissions.none()))
    assert problem_with(guild.channels[10], ME) is None
    assert "View Channel, Send Messages, Embed Links" in problem_with(
        guild.channels[11], ME
    )


def test_panel_embed_shows_each_status():
    here, other = FakeChannel(10), FakeChannel(20, public=True)
    guild = FakeGuild(here, other)
    settings = {
        "patchnotes_channel_id": 10,
        "leaderboard_announcements_channel_id": 20,
        "interest_channel_id": 99,  # deleted
        "mod_log_channel_id": 20,  # public: warned
    }
    embed = panel_embed(guild, here, settings)
    values = [f.value for f in embed.fields]
    assert values[0].startswith("🟢 Connected here")
    assert values[1].startswith("🟢 Connected in <#20>")
    assert values[2].startswith("❌ Its channel was deleted")
    off = panel_embed(guild, here, dict.fromkeys(settings))
    assert off.fields[0].value.startswith("⚪ Not connected")
    assert "⚠️ Everyone can see this channel" in values[3]
    assert all(t.description in v for t, v in zip(rules.TYPES, values))


@pytest.fixture
async def setup(db):
    repo = GuildSettingsRepository(db)
    here, other = FakeChannel(10), FakeChannel(20)
    blocked = FakeChannel(30, discord.Permissions(view_channel=True))
    guild = FakeGuild(here, other, blocked)
    panel = ChannelsPanel(ChannelService(repo), guild, here, await repo.all(1), 7)
    return repo, panel


async def test_toggle_turns_on_here_then_off(setup):
    repo, panel = setup
    button = panel.toggles["patchnotes_channel_id"]
    await button.callback(FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "patchnotes_channel_id") == 10
    assert button.style == discord.ButtonStyle.success
    await button.callback(i := FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "patchnotes_channel_id") is None
    assert button.style == discord.ButtonStyle.secondary
    assert "disconnected" in i.edits[0]["embed"].description


async def test_toggle_moves_a_notification_here(setup):
    repo, panel = setup
    await repo.set(1, "interest_channel_id", 20)
    panel.settings["interest_channel_id"] = 20
    await panel.toggles["interest_channel_id"].callback(
        i := FakeInteraction(FakeUser(7))
    )
    assert await repo.get(1, "interest_channel_id") == 10
    assert "moved from <#20>" in i.edits[0]["embed"].description


async def test_picker_sets_another_channel_after_choosing_a_type(setup, monkeypatch):
    repo, panel = setup
    pick = SimpleNamespace(id=20, mention="<#20>")
    monkeypatch.setattr(type(panel.channel_menu), "values", property(lambda s: [pick]))
    await panel._choose_channel(i := FakeInteraction(FakeUser(7)))
    assert "Choose a notification" in i.edits[0]["embed"].description

    monkeypatch.setattr(
        type(panel.kind_menu), "values", property(lambda s: ["mod_log_channel_id"])
    )
    await panel._choose_kind(FakeInteraction(FakeUser(7)))
    await panel._choose_channel(FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "mod_log_channel_id") == 20
    assert panel.picking is None


async def test_picker_refuses_a_channel_the_bot_cant_post_in(setup, monkeypatch):
    repo, panel = setup
    pick = SimpleNamespace(id=30, mention="<#30>")
    monkeypatch.setattr(type(panel.channel_menu), "values", property(lambda s: [pick]))
    panel.picking = rules.channel_type("patchnotes_channel_id")
    await panel._choose_channel(i := FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "patchnotes_channel_id") is None
    assert "I need **Send Messages, Embed Links**" in i.edits[0]["embed"].description


async def test_connecting_is_private_and_posts_nothing_in_the_channel(setup):
    repo, panel = setup
    await panel.toggles["interest_channel_id"].callback(
        i := FakeInteraction(FakeUser(7))
    )
    assert panel.here.sent == []
    notice = i.edits[0]["embed"].description
    assert notice.startswith("🟢 🏦 **Bank interest** connected in <#10>")
    [card] = i.followups
    assert card["ephemeral"]
    assert card["embed"].title.endswith("🏦 Bank interest connected here")

    await panel.toggles["interest_channel_id"].callback(
        i := FakeInteraction(FakeUser(7))
    )
    [card] = i.followups
    assert (
        card["ephemeral"]
        and card["embed"].title == "⚪ Bank interest disconnected here"
    )
    assert panel.here.sent == []


async def test_the_example_menu_shows_the_chosen_example_privately(setup, monkeypatch):
    _, panel = setup
    monkeypatch.setattr(
        type(panel.example_menu), "values", property(lambda s: ["interest_channel_id"])
    )
    sent = []

    async def defer(**kwargs):
        sent.append(("defer", kwargs))

    async def followup(**kwargs):
        sent.append(("followup", kwargs))

    i = SimpleNamespace(
        response=SimpleNamespace(defer=defer), followup=SimpleNamespace(send=followup)
    )
    await panel._show_example(i)
    assert sent[0] == ("defer", {"ephemeral": True, "thinking": True})
    _, reply = sent[1]
    [example] = reply["embeds"]
    assert reply["ephemeral"]
    assert example.footer.text == "📋 Example Bank interest notification"


async def test_every_type_has_an_example():
    from butterbot.features.channels.examples import example_embeds

    guild = SimpleNamespace(me=None)
    for kind in rules.TYPES:
        if kind.key == "mod_log_channel_id":
            continue  # needs the bot's member in a real server
        found = await example_embeds(kind.key, None, guild)
        assert found, kind.key
        assert all(e.footer.text.startswith("📋 Example") for e in found)


async def test_an_archived_thread_isnt_called_deleted():
    here = FakeChannel(10)
    guild = FakeGuild(here)
    thread = FakeChannel(40)
    thread.guild = guild
    guild.archived[40] = thread
    settings = {t.key: None for t in rules.TYPES}
    settings |= {"patchnotes_channel_id": 40, "interest_channel_id": 99}
    fetched = await fetch_uncached(guild, settings)
    assert fetched == {40: thread}
    embed = panel_embed(guild, here, settings, fetched=fetched)
    values = {f.name: f.value for f in embed.fields}
    assert values["🛠️ Patch notes"].startswith("🟢 Connected in <#40>")
    assert values["🏦 Bank interest"].startswith("❌ Its channel was deleted")


def test_the_mod_log_field_says_which_events_it_posts():
    here = FakeChannel(10)
    settings = {t.key: None for t in rules.TYPES}

    def mod_log(embed):
        return next(f.value for f in embed.fields if f.name == "🔨 Mod log")

    assert "**Posts:** All events" in mod_log(
        panel_embed(FakeGuild(here), here, settings)
    )
    only = frozenset({rules.EDITS})
    embed = panel_embed(FakeGuild(here), here, settings, events=only)
    assert "**Posts:** Edited messages" in mod_log(embed)


async def test_the_events_page_saves_the_choice_and_goes_back(setup):
    repo, panel = setup
    await press(panel, "Mod log events", i := FakeInteraction(FakeUser(7)))
    page = i.edits[0]["view"]
    assert i.edits[0]["embed"].title.endswith("Mod log events")
    assert "isn't connected yet" in i.edits[0]["embed"].description
    assert all(o.default for o in page.menu.options)  # everything, to start

    async def choose(*picked):
        i = FakeInteraction(FakeUser(7), values=list(picked))
        page.menu._refresh_state(i, i.data)  # as discord.py does
        await page.menu.callback(i)
        return i

    i = await choose("edits", "deletes")
    assert await repo.mod_log(1) == (None, "edits,deletes")
    assert panel.events == {"edits", "deletes"}
    assert [o.value for o in page.menu.options if o.default] == ["edits", "deletes"]
    assert "Edited messages, Deleted messages" in i.edits[0]["embed"].fields[0].value

    await choose(*rules.ALL_EVENTS)  # all again: saved as unset
    assert await repo.mod_log(1) == (None, None)

    panel.stop()  # the panel timed out while the events page was open
    await press(page, "Back", i := FakeInteraction(FakeUser(7)))
    back = i.edits[0]["view"]
    assert isinstance(back, ChannelsPanel) and not back.is_finished()
    assert back.events == rules.ALL_EVENTS
    assert i.edits[0]["embed"].title.endswith("Notifications")


async def test_the_command_answers_first_then_sends_the_panel(db):
    from butterbot.features.channels.cog import Channels
    from tests.fakes import FakeBot

    bot = FakeBot(db)
    bot.owner_id = 1  # not the user below: a mod
    here = FakeChannel(10)
    guild = FakeGuild(here)
    await bot.channels.repo.set(1, "patchnotes_channel_id", 99)  # deleted
    await bot.channels.repo.set_mod_log_events(1, "edits")
    cog = Channels(bot)
    i = FakeInteraction(FakeUser(7), channel=here)
    i.guild = guild
    await cog.notifications.callback(cog, i)
    [reply] = i.followups
    assert reply["ephemeral"] and isinstance(reply["view"], ChannelsPanel)
    assert reply["view"].events == {"edits"}
    assert "deleted" in reply["embed"].fields[0].value
