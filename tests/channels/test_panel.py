"""The /notifications panel: the overview, each notification's page and the
permission checks."""

from types import SimpleNamespace

import discord
import pytest

from butterbot.features.channels import rules
from butterbot.features.channels.repository import GuildSettingsRepository
from butterbot.features.channels.service import ChannelService
from butterbot.features.channels.views import (
    NotificationPage,
    Overview,
    Panel,
    fetch_uncached,
    overview_embed,
    page_embed,
    problem_with,
)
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


def settings_with(**set_):
    return {t.key: None for t in rules.TYPES} | set_


def overview_lines(embed) -> dict[str, str]:
    """The overview's line for each notification, by its name."""
    lines = {}
    for line in embed.description.splitlines():
        for kind in rules.TYPES:
            prefix = f"{kind.emoji} **{kind.name}** "
            if line.startswith(prefix):
                lines[kind.name] = line.removeprefix(prefix)
    return lines


def test_the_overview_has_one_short_line_each():
    here, other = FakeChannel(10), FakeChannel(20, public=True)
    guild = FakeGuild(here, other)
    settings = settings_with(
        patchnotes_channel_id=10,
        leaderboard_announcements_channel_id=20,
        interest_channel_id=99,  # deleted
        mod_log_channel_id=20,  # public: warned
    )
    panel = Panel(None, guild, here, settings, 7)
    lines = overview_lines(overview_embed(panel))
    assert lines == {
        "Patch notes": "🟢 here",
        "Daily leaderboards": "🟢 in <#20>",
        "Bank interest": "❌ Channel deleted",
        "Mod log": "🟢 in <#20> · ⚠️ public",
    }
    panel.events = {rules.MOD_LOG: frozenset({rules.EDITS, rules.BANS})}
    panel.settings["mod_log_channel_id"] = 10
    assert overview_lines(overview_embed(panel))["Mod log"] == "🟢 here · 2 of 7 events"
    panel.settings = settings_with()
    assert set(overview_lines(overview_embed(panel)).values()) == {"⚪ Off"}


async def test_overview_buttons_are_coloured_by_state():
    here = FakeChannel(10)
    settings = settings_with(patchnotes_channel_id=10, interest_channel_id=99)
    view = Overview(Panel(None, FakeGuild(here), here, settings, 7))
    styles = {k: b.style for k, b in buttons(view).items()}
    assert styles["Patch notes"] == discord.ButtonStyle.success
    assert styles["Bank interest"] == discord.ButtonStyle.danger
    assert styles["Mod log"] == discord.ButtonStyle.secondary


def test_the_page_says_what_it_posts_and_where():
    here, other = FakeChannel(10), FakeChannel(20, public=True)
    panel = Panel(None, FakeGuild(here, other), here, settings_with(), 7)
    mod_log = rules.channel_type("mod_log_channel_id")
    embed = page_embed(panel, mod_log)
    assert embed.title == "🔨 Mod log"
    assert mod_log.description in embed.description
    fields = {f.name: f.value for f in embed.fields}
    assert fields["Status"] == "⚪ Off"
    assert fields["Events"].startswith("All events")
    panel.settings["mod_log_channel_id"] = 20
    status = page_embed(panel, mod_log).fields[0].value
    assert status.startswith("🟢 Posting in <#20>")
    assert "⚠️ Everyone can see this channel" in status
    interest = rules.channel_type("interest_channel_id")
    assert [f.name for f in page_embed(panel, interest).fields] == ["Status"]


@pytest.fixture
async def setup(db):
    repo = GuildSettingsRepository(db)
    here, other = FakeChannel(10), FakeChannel(20)
    blocked = FakeChannel(30, discord.Permissions(view_channel=True))
    guild = FakeGuild(here, other, blocked)
    panel = Panel(ChannelService(repo), guild, here, await repo.all(1), 7)
    return repo, panel


async def open_page(panel, name):
    """Press a notification's button on the overview; returns its page."""
    await press(Overview(panel), name, i := FakeInteraction(FakeUser(7)))
    page = i.edits[0]["view"]
    assert isinstance(page, NotificationPage)
    return page


def buttons(view) -> dict[str, discord.ui.Button]:
    """The view's buttons by label."""
    return {c.label: c for c in view.children if isinstance(c, discord.ui.Button)}


def labels(view):
    return [c.label for c in view.children if isinstance(c, discord.ui.Button)]


async def test_connect_here_then_disconnect(setup):
    repo, panel = setup
    page = await open_page(panel, "Patch notes")
    assert labels(page)[:3] == ["Connect here", "Example", "Back"]
    await press(page, "Connect here", i := FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "patchnotes_channel_id") == 10
    assert i.edits[0]["embed"].description.startswith("✅ Connected here")
    assert i.followups == [] and panel.here.sent == []  # nothing posted anywhere
    page = i.edits[0]["view"]
    assert labels(page)[:3] == ["Disconnect", "Example", "Back"]

    await press(page, "Disconnect", i := FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "patchnotes_channel_id") is None
    assert "Disconnected" in i.edits[0]["embed"].description


async def test_move_here_says_where_it_came_from(setup):
    repo, panel = setup
    await repo.set(1, "interest_channel_id", 20)
    panel.settings["interest_channel_id"] = 20
    page = await open_page(panel, "Bank interest")
    assert labels(page)[:2] == ["Move here", "Disconnect"]
    await press(page, "Move here", i := FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "interest_channel_id") == 10
    assert "moved from <#20>" in i.edits[0]["embed"].description


async def test_the_channel_picker_connects_another_channel(setup, monkeypatch):
    repo, panel = setup
    page = await open_page(panel, "Mod log")
    pick = SimpleNamespace(id=20, mention="<#20>")
    monkeypatch.setattr(type(page.channel_menu), "values", property(lambda s: [pick]))
    await page.channel_menu.callback(i := FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "mod_log_channel_id") == 20
    assert i.edits[0]["embed"].description.startswith("✅ Connected in <#20>")


async def test_the_picker_refuses_a_channel_the_bot_cant_post_in(setup, monkeypatch):
    repo, panel = setup
    page = await open_page(panel, "Patch notes")
    for id in (30, 99):  # no permissions; not visible to the bot
        pick = SimpleNamespace(id=id, mention=f"<#{id}>")
        monkeypatch.setattr(
            type(page.channel_menu), "values", property(lambda s, pick=pick: [pick])
        )
        await page.channel_menu.callback(i := FakeInteraction(FakeUser(7)))
        notice = i.edits[0]["embed"].description
        assert notice.startswith("❌")
    assert await repo.get(1, "patchnotes_channel_id") is None
    assert "can't see <#99>" in notice


async def test_the_example_button_shows_an_example_privately(setup, monkeypatch):
    _, panel = setup
    page = await open_page(panel, "Bank interest")
    sent = []

    async def defer(**kwargs):
        sent.append(("defer", kwargs))

    async def followup(**kwargs):
        sent.append(("followup", kwargs))

    i = SimpleNamespace(
        response=SimpleNamespace(defer=defer), followup=SimpleNamespace(send=followup)
    )
    await press(page, "Example", i)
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
    settings = settings_with(patchnotes_channel_id=40, interest_channel_id=99)
    fetched = await fetch_uncached(guild, settings)
    assert fetched == {40: thread}
    panel = Panel(None, guild, here, settings, 7, fetched=fetched)
    lines = overview_lines(overview_embed(panel))
    assert lines["Patch notes"] == "🟢 in <#40>"
    assert lines["Bank interest"] == "❌ Channel deleted"
    # A channel the bot already knows was deleted isn't asked about again.
    asked = []
    guild.fetch_channel = lambda channel_id: asked.append(channel_id)
    assert await fetch_uncached(guild, {"interest_channel_id": 99}, {99}) == {}
    assert asked == []


async def test_the_service_connects_and_clears_a_deleted_mark(db):
    service = ChannelService(GuildSettingsRepository(db))
    service.gone.add(20)
    await service.connect(1, "mod_log_channel_id", 20)
    assert service.gone == set()
    await service.set_events(1, rules.MOD_LOG, rules.ALL_EVENTS - {rules.BANS})
    settings, events = await service.panel_settings(1)
    assert settings["mod_log_channel_id"] == 20
    assert rules.BANS not in events[rules.MOD_LOG]
    assert events[rules.LEADERBOARDS] == rules.keys(rules.LEADERBOARD_EVENTS)
    await service.disconnect(1, "mod_log_channel_id")
    assert (await service.panel_settings(1))[0]["mod_log_channel_id"] is None


def test_a_notification_is_on_off_or_gone():
    assert rules.state(None, exists=False) is rules.State.OFF
    assert rules.state(5, exists=True) is rules.State.ON
    assert rules.state(5, exists=False) is rules.State.GONE


async def test_the_events_menu_saves_the_ticked_events(setup):
    repo, panel = setup
    page = await open_page(panel, "Mod log")
    assert page.events_menu.row == 2 and page.events_menu.min_values == 0
    assert all(o.default for o in page.events_menu.options)  # everything, to start

    async def choose(page, *picked):
        i = FakeInteraction(FakeUser(7), values=list(picked))
        page.events_menu._refresh_state(i, i.data)  # as discord.py does
        await page.events_menu.callback(i)
        return i

    i = await choose(page, "edits", "deletes")
    assert await repo.mod_log(1) == (None, "edits,deletes")
    assert panel.events[rules.MOD_LOG] == {"edits", "deletes"}
    embed = i.edits[0]["embed"]
    assert embed.description.startswith("✅ Saved.")
    assert "Edited messages, Deleted messages" in embed.fields[1].value
    page = i.edits[0]["view"]
    ticked = [o.value for o in page.events_menu.options if o.default]
    assert ticked == ["edits", "deletes"]

    await choose(page, *rules.ALL_EVENTS)  # all again: saved as unset
    assert await repo.mod_log(1) == (None, None)

    other = await open_page(panel, "Patch notes")
    assert other.events_menu is None  # only some types have events


async def test_leaderboards_have_their_own_events_menu(setup):
    repo, panel = setup
    page = await open_page(panel, "Daily leaderboards")
    assert [o.label for o in page.events_menu.options] == [
        "Server leaderboards",
        "Valorant leaderboard",
        "TFT leaderboard",
        "Lottery draw",
    ]
    i = FakeInteraction(FakeUser(7), values=["server", "lottery"])
    page.events_menu._refresh_state(i, i.data)
    await page.events_menu.callback(i)
    assert await repo.events(1, rules.LEADERBOARDS) == "server,lottery"
    assert await repo.mod_log(1) == (None, None)  # the mod log's are untouched
    assert "Server leaderboards, Lottery draw" in i.edits[0]["embed"].fields[1].value


async def test_back_returns_to_a_fresh_overview(setup):
    repo, panel = setup
    page = await open_page(panel, "Patch notes")
    await press(page, "Connect here", i := FakeInteraction(FakeUser(7)))
    page = i.edits[0]["view"]
    await press(page, "Back", i := FakeInteraction(FakeUser(7)))
    back = i.edits[0]["view"]
    assert isinstance(back, Overview) and not back.is_finished()
    assert page.is_finished()
    assert buttons(back)["Patch notes"].style == discord.ButtonStyle.success
    assert back.origin is i  # greys itself out on the right message
    assert i.edits[0]["embed"].title.endswith("Notifications")


async def test_the_command_answers_first_then_sends_the_overview(db):
    from butterbot.features.channels.cog import Channels
    from tests.fakes import FakeBot

    bot = FakeBot(db)
    bot.owner_id = 1  # not the user below: a mod
    here = FakeChannel(10)
    guild = FakeGuild(here)
    await bot.channels.repo.set(1, "patchnotes_channel_id", 99)  # deleted
    await bot.channels.repo.set_events(1, rules.MOD_LOG, "edits")
    cog = Channels(bot)
    i = FakeInteraction(FakeUser(7), channel=here)
    i.guild = guild
    await cog.notifications.callback(cog, i)
    [reply] = i.followups
    view = reply["view"]
    assert reply["ephemeral"] and isinstance(view, Overview)
    assert view.panel.events[rules.MOD_LOG] == {"edits"}
    assert "Error log" not in buttons(view)  # owner only
    assert view.origin is i
    assert overview_lines(reply["embed"])["Patch notes"] == "❌ Channel deleted"
