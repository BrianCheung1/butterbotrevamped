"""The /notifications panel: the overview, each notification's page and the
permission checks."""

from types import SimpleNamespace

import discord
import pytest

from butterbot.features.channels import rules
from butterbot.features.channels.repository import GuildSettingsRepository
from butterbot.features.channels.service import ChannelService
from butterbot.features.channels.views import (
    NotificationsPanel,
    Panel,
    fetch_uncached,
    overview_items,
    page_items,
    problem_with,
)
from tests.fakes import FakeInteraction, FakeUser, http_error, items, layout_text, press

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


def overview_lines(panel) -> dict[str, str]:
    """The overview's line for each notification, by its name."""
    lines = {}
    for line in layout_text(overview_items(panel)).splitlines():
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
    lines = overview_lines(panel)
    assert lines == {
        "Patch notes": "On · <#10>",
        "Daily leaderboards": "On · <#20>",
        "Bank interest": "❌ Channel deleted",
        "Mod log": "On · <#20> · ⚠️ public",
    }
    panel.events = {rules.MOD_LOG: frozenset({rules.EDITS, rules.BANS})}
    panel.settings["mod_log_channel_id"] = 10
    assert overview_lines(panel)["Mod log"] == "On · <#10> · 2 of 7 events"
    panel.settings = settings_with()
    assert set(overview_lines(panel).values()) == {"Off"}


async def test_overview_buttons_are_grey_unless_broken():
    here = FakeChannel(10)
    settings = settings_with(patchnotes_channel_id=10, interest_channel_id=99)
    view = NotificationsPanel(Panel(None, FakeGuild(here), here, settings, 7))
    view.redraw()
    rows = {k: (b.label, b.style) for k, b in row_buttons(view).items()}
    assert rows["Patch notes"] == ("Change", discord.ButtonStyle.secondary)
    assert rows["Bank interest"] == ("Fix", discord.ButtonStyle.danger)
    assert rows["Mod log"] == ("Set up", discord.ButtonStyle.secondary)


def test_the_page_says_what_it_posts_and_where():
    here, other = FakeChannel(10), FakeChannel(20, public=True)
    panel = Panel(None, FakeGuild(here, other), here, settings_with(), 7)
    mod_log = rules.channel_type("mod_log_channel_id")
    page = layout_text(page_items(panel, mod_log))
    assert page.startswith("## 🔨 Mod log")
    assert mod_log.description in page
    assert "**Status**\nOff" in page
    assert "**Events**\nAll events" in page
    panel.settings["mod_log_channel_id"] = 20
    page = layout_text(page_items(panel, mod_log))
    assert "**Status**\nOn · posting in <#20>" in page
    assert "⚠️ Everyone can see this channel" in page
    interest = rules.channel_type("interest_channel_id")
    assert "**Events**" not in layout_text(page_items(panel, interest))


@pytest.fixture
async def setup(db):
    repo = GuildSettingsRepository(db)
    here, other = FakeChannel(10), FakeChannel(20)
    blocked = FakeChannel(30, discord.Permissions(view_channel=True))
    guild = FakeGuild(here, other, blocked)
    panel = Panel(ChannelService(repo), guild, here, await repo.all(1), 7)
    return repo, panel


def row_buttons(view) -> dict[str, discord.ui.Button]:
    """The overview's button beside each notification, by its name."""
    found = {}
    for section in items(view):
        if isinstance(section, discord.ui.Section):
            text = layout_text(section.children)
            for kind in rules.TYPES:
                if f"**{kind.name}**" in text:
                    found[kind.name] = section.accessory
    return found


async def open_page(panel, name):
    """Press a notification's button on the overview; returns the panel."""
    view = NotificationsPanel(panel)
    view.redraw()
    await row_buttons(view)[name].callback(i := FakeInteraction(FakeUser(7)))
    assert i.edits[0]["view"] is view and view.kind.name == name
    return view


def notice(interaction) -> str:
    """The one-line result a click drew under the heading."""
    return layout_text(interaction.edits[0]["view"]).splitlines()[1]


def labels(view):
    return [c.label for c in items(view) if isinstance(c, discord.ui.Button)]


async def test_connect_here_then_disconnect(setup):
    repo, panel = setup
    page = await open_page(panel, "Patch notes")
    assert labels(page)[:3] == ["Connect here", "Example", "Back"]
    await press(page, "Connect here", i := FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "patchnotes_channel_id") == 10
    assert notice(i).startswith("✅ Connected here")
    assert i.followups == [] and panel.here.sent == []  # nothing posted anywhere
    page = i.edits[0]["view"]
    assert labels(page)[:3] == ["Disconnect", "Example", "Back"]

    await press(page, "Disconnect", i := FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "patchnotes_channel_id") is None
    assert "Disconnected" in notice(i)


async def test_move_here_says_where_it_came_from(setup):
    repo, panel = setup
    await repo.set(1, "interest_channel_id", 20)
    panel.settings["interest_channel_id"] = 20
    page = await open_page(panel, "Bank interest")
    assert labels(page)[:2] == ["Move here", "Disconnect"]
    await press(page, "Move here", i := FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "interest_channel_id") == 10
    assert "moved from <#20>" in notice(i)


async def test_the_channel_picker_connects_another_channel(setup, monkeypatch):
    repo, panel = setup
    page = await open_page(panel, "Mod log")
    pick = SimpleNamespace(id=20, mention="<#20>")
    monkeypatch.setattr(type(page.channel_menu), "values", property(lambda s: [pick]))
    await page.channel_menu.callback(i := FakeInteraction(FakeUser(7)))
    assert await repo.get(1, "mod_log_channel_id") == 20
    assert notice(i).startswith("✅ Connected in <#20>")


async def test_the_picker_refuses_a_channel_the_bot_cant_post_in(setup, monkeypatch):
    repo, panel = setup
    page = await open_page(panel, "Patch notes")
    for id in (30, 99):  # no permissions; not visible to the bot
        pick = SimpleNamespace(id=id, mention=f"<#{id}>")
        monkeypatch.setattr(
            type(page.channel_menu), "values", property(lambda s, pick=pick: [pick])
        )
        await page.channel_menu.callback(i := FakeInteraction(FakeUser(7)))
        said = notice(i)
        assert said.startswith("❌")
    assert await repo.get(1, "patchnotes_channel_id") is None
    assert "can't see <#99>" in said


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
    assert reply["ephemeral"] and "embeds" not in reply  # a V2 card goes alone
    assert layout_text(reply["view"]).endswith(
        "-# 📋 Example Bank interest notification"
    )


async def test_every_type_has_an_example():
    from butterbot.features.channels.examples import example_posts

    guild = SimpleNamespace(me=None)
    for kind in rules.TYPES:
        if kind.key == "mod_log_channel_id":
            continue  # needs the bot's member in a real server
        found = await example_posts(kind.key, None, guild)
        assert found, kind.key
        for post in found:
            marked = (
                layout_text(post).split("\n")[-1]
                if isinstance(post, discord.ui.LayoutView)
                else f"-# {post.footer.text}"
            )
            assert marked.startswith("-# 📋 Example"), kind.key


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
    lines = overview_lines(panel)
    assert lines["Patch notes"] == "On · <#40>"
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
    assert page.events_menu.min_values == 0
    assert all(o.default for o in page.events_menu.options)  # everything, to start

    async def choose(page, *picked):
        i = FakeInteraction(FakeUser(7), values=list(picked))
        page.events_menu._refresh_state(i, i.data)  # as discord.py does
        await page.events_menu.callback(i)
        return i

    i = await choose(page, "edits", "deletes")
    assert await repo.mod_log(1) == (None, "edits,deletes")
    assert panel.events[rules.MOD_LOG] == {"edits", "deletes"}
    assert notice(i).startswith("✅ Saved.")
    assert "Edited messages, Deleted messages" in layout_text(page)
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
    assert "Server leaderboards, Lottery draw" in layout_text(page)


async def test_back_returns_to_a_fresh_overview(setup):
    repo, panel = setup
    page = await open_page(panel, "Patch notes")
    await press(page, "Connect here", i := FakeInteraction(FakeUser(7)))
    page = i.edits[0]["view"]
    await press(page, "Back", i := FakeInteraction(FakeUser(7)))
    assert i.edits[0]["view"] is page and page.kind is None
    assert row_buttons(page)["Patch notes"].style == discord.ButtonStyle.secondary
    assert layout_text(page).startswith("## 📋 Notifications")
    assert i.edits[0]["embed"] is None  # one V2 message throughout


async def test_the_command_answers_first_then_sends_the_overview(db):
    from butterbot.features.channels.cog import Channels
    from tests.fakes import FakeBot

    bot = FakeBot(db)
    bot.owner_ids = {1}  # not the user below: a mod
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
    assert reply["ephemeral"] and isinstance(view, NotificationsPanel)
    assert "embed" not in reply
    assert view.panel.events[rules.MOD_LOG] == {"edits"}
    assert "Error log" not in row_buttons(view)  # owner only
    assert view.origin is i  # greys itself out on the right message
    assert overview_lines(view.panel)["Patch notes"] == "❌ Channel deleted"


def test_the_owners_logs_are_apart_and_marked():
    """Error log, Crash log and Backups sit under their own Owner only
    heading; a mod's panel has neither."""
    from butterbot.features.channels.views import OWNER_ONLY

    here = FakeChannel(10)
    owner = Panel(
        None, FakeGuild(here), here, settings_with(), 7, rules.visible_types(owner=True)
    )
    text = layout_text(overview_items(owner))
    heading = text.index(f"**{OWNER_ONLY}**")
    assert text.index("**Mod log**") < heading < text.index("**Error log**")
    assert text.index("**Crash log**") > heading and text.index("**Backups**") > heading
    view = NotificationsPanel(owner)
    assert sum(1 for _ in view.walk_children()) <= 40  # Discord's limit
    error_log = next(k for k in owner.kinds if k.name == "Error log")
    assert OWNER_ONLY in layout_text(page_items(owner, error_log))

    mod = Panel(None, FakeGuild(here), here, settings_with(), 7)
    assert OWNER_ONLY not in layout_text(overview_items(mod))
    patch_notes = next(k for k in mod.kinds if k.name == "Patch notes")
    assert OWNER_ONLY not in layout_text(page_items(mod, patch_notes))
