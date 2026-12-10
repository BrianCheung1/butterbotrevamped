"""The /notifications panel: toggles, the channel picker and the permission checks."""

from types import SimpleNamespace

import discord
import pytest

from butterbot.features.channels import rules
from butterbot.features.channels.cog import ChannelsPanel, panel_embed, problem_with
from butterbot.features.channels.repository import GuildSettingsRepository
from butterbot.features.channels.service import ChannelService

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

    def get_channel_or_thread(self, channel_id):
        return self.channels.get(channel_id)


class FakeInteraction:
    def __init__(self, values=None):
        self.user = SimpleNamespace(id=7)
        self.edits = []
        self.private = []  # follow-up messages only the user sees
        self.response = SimpleNamespace(edit_message=self._edit)
        self.followup = SimpleNamespace(send=self._followup)

    async def _edit(self, **kwargs):
        self.edits.append(kwargs)

    async def _followup(self, **kwargs):
        self.private.append(kwargs)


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
    await button.callback(FakeInteraction())
    assert await repo.get(1, "patchnotes_channel_id") == 10
    assert button.style == discord.ButtonStyle.success
    await button.callback(i := FakeInteraction())
    assert await repo.get(1, "patchnotes_channel_id") is None
    assert button.style == discord.ButtonStyle.secondary
    assert "disconnected" in i.edits[0]["embed"].description


async def test_toggle_moves_a_notification_here(setup):
    repo, panel = setup
    await repo.set(1, "interest_channel_id", 20)
    panel.settings["interest_channel_id"] = 20
    await panel.toggles["interest_channel_id"].callback(i := FakeInteraction())
    assert await repo.get(1, "interest_channel_id") == 10
    assert "moved from <#20>" in i.edits[0]["embed"].description


async def test_picker_sets_another_channel_after_choosing_a_type(setup, monkeypatch):
    repo, panel = setup
    pick = SimpleNamespace(id=20, mention="<#20>")
    monkeypatch.setattr(type(panel.channel_menu), "values", property(lambda s: [pick]))
    await panel._choose_channel(i := FakeInteraction())
    assert "Choose a notification" in i.edits[0]["embed"].description

    monkeypatch.setattr(
        type(panel.kind_menu), "values", property(lambda s: ["mod_log_channel_id"])
    )
    await panel._choose_kind(FakeInteraction())
    await panel._choose_channel(FakeInteraction())
    assert await repo.get(1, "mod_log_channel_id") == 20
    assert panel.picking is None


async def test_picker_refuses_a_channel_the_bot_cant_post_in(setup, monkeypatch):
    repo, panel = setup
    pick = SimpleNamespace(id=30, mention="<#30>")
    monkeypatch.setattr(type(panel.channel_menu), "values", property(lambda s: [pick]))
    panel.picking = rules.channel_type("patchnotes_channel_id")
    await panel._choose_channel(i := FakeInteraction())
    assert await repo.get(1, "patchnotes_channel_id") is None
    assert "I need **Send Messages, Embed Links**" in i.edits[0]["embed"].description


async def test_connecting_is_private_and_posts_nothing_in_the_channel(setup):
    repo, panel = setup
    await panel.toggles["interest_channel_id"].callback(i := FakeInteraction())
    assert panel.here.sent == []
    notice = i.edits[0]["embed"].description
    assert notice.startswith("🟢 🏦 **Bank interest** connected in <#10>")
    [card] = i.private
    assert card["ephemeral"]
    assert card["embed"].title.endswith("🏦 Bank interest connected here")

    await panel.toggles["interest_channel_id"].callback(i := FakeInteraction())
    [card] = i.private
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
