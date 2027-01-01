"""The welcome card a server gets when the bot joins: where it goes, and its
Set up channels and All commands buttons."""

from types import SimpleNamespace

import discord

from butterbot.features.channels import welcome
from butterbot.features.channels.cog import Channels
from butterbot.features.channels.views import NotificationsPanel
from tests.fakes import FakeBot, FakeInteraction, FakeUser, layout_text, press

CAN = discord.Permissions(view_channel=True, send_messages=True)
CANT = discord.Permissions(view_channel=True)


class Channel:
    def __init__(self, id, position, perms=CAN):
        self.id, self.position, self.perms = id, position, perms
        self.mention = f"<#{id}>"
        self.sent = []

    def permissions_for(self, who):
        return self.perms

    async def send(self, **kwargs):
        self.sent.append(kwargs)


class Guild:
    def __init__(self, *channels, system=None, members=()):
        self.id, self.name, self.member_count = 1, "Test server", 5
        self.me = object()
        self.text_channels = list(channels)
        self.system_channel = system
        self.members = list(members)
        for c in channels:
            c.guild = self

    def get_member(self, user_id):
        return next((m for m in self.members if m.id == user_id), None)


def test_the_card_goes_to_the_system_channel_first():
    first, system = Channel(1, 0), Channel(2, 5)
    assert welcome.welcome_channel(Guild(first, system, system=system)) is system


def test_else_the_first_channel_the_bot_can_post_in():
    locked, later, open_ = Channel(1, 0, CANT), Channel(2, 9), Channel(3, 1)
    system = Channel(4, 2, CANT)
    guild = Guild(locked, later, open_, system)
    guild.system_channel = system
    assert welcome.welcome_channel(guild) is open_
    assert welcome.welcome_channel(Guild(Channel(1, 0, CANT))) is None


async def test_joining_a_server_posts_the_welcome_card(db):
    cog = Channels(FakeBot(db))
    here = Channel(1, 0)
    await cog.on_guild_join(Guild(here))
    [post] = here.sent
    card = post["view"]
    assert isinstance(card, welcome.WelcomeCard)
    text = layout_text(card)
    assert "## 👋 Thanks for adding Butterbot!" in text
    assert "**/daily**" in text and "/settings notifications" in text
    await cog.on_guild_join(Guild(Channel(1, 0, CANT)))  # nowhere to post: quiet


def _click(bot, guild, user):
    i = FakeInteraction(user, channel=guild.text_channels[0])
    i.guild, i.client = guild, bot
    return i


async def test_set_up_channels_is_for_mods(db):
    bot = FakeBot(db)
    cog = Channels(bot)
    member = SimpleNamespace(
        id=7, guild_permissions=discord.Permissions(moderate_members=False)
    )
    guild = Guild(Channel(1, 0), members=[member])
    card = cog._welcome()

    i = _click(bot, guild, FakeUser(7))
    await press(card, "Set up channels", i)
    assert i.sent[0]["ephemeral"] and "Only mods" in i.sent[0]["embed"].description

    member.guild_permissions = discord.Permissions(moderate_members=True)
    guild.channels = {}
    guild.get_channel_or_thread = lambda channel_id: None
    mod = _click(bot, guild, FakeUser(7))
    await press(card, "Set up channels", mod)
    [reply] = mod.followups
    assert reply["ephemeral"] and isinstance(reply["view"], NotificationsPanel)


async def test_all_commands_opens_help_privately(db):
    bot = FakeBot(db)
    help_screen = object()
    bot.get_cog = lambda name: SimpleNamespace(help=lambda owner: help_screen)
    cog = Channels(bot)
    i = _click(bot, Guild(Channel(1, 0)), FakeUser(7))
    await press(cog._welcome(), "All commands", i)
    assert i.sent[0] == {"view": help_screen, "ephemeral": True}
