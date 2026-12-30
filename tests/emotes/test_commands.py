"""/emote copy (the request, approve, deny, expiry) and /emote delete, run end
to end against a fake server."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import aiohttp
import discord
import pytest

from butterbot.core import lasting
from butterbot.core.clock import utcnow
from butterbot.core.replies import NO_PINGS
from butterbot.features.emotes import views
from butterbot.features.emotes.cog import Emotes
from butterbot.features.emotes.rules import EmoteError
from tests.fakes import (
    FakeBot,
    FakeChannel,
    FakeInteraction,
    FakeMessage,
    fill,
    http_error,
    layout_text,
    pick,
    press,
    redrawn,
)


class Person:
    """A member: may manage emojis or not, and keeps the DMs it gets."""

    def __init__(self, user_id: int, manage: bool = False) -> None:
        self.id = user_id
        self.name = self.display_name = f"user{user_id}"
        self.mention = f"<@{user_id}>"
        self.display_avatar = SimpleNamespace(url="https://example.com/a.png")
        self.guild_permissions = SimpleNamespace(manage_emojis_and_stickers=manage)
        self.dms: list[discord.Embed] = []

    async def send(self, embed=None, **kwargs) -> None:
        self.dms.append(embed)

    def __str__(self) -> str:
        return self.name


class Emoji(discord.PartialEmoji):
    """A server emoji that can be read and deleted."""

    def __init__(self, emoji_id: int, name: str, animated: bool = False) -> None:
        super().__init__(name=name, id=emoji_id, animated=animated)
        self.deleted = False
        self.fail: Exception | None = None
        self.server = None

    async def read(self) -> bytes:
        return b"PNG"

    async def delete(self, reason=None) -> None:
        if self.fail:
            raise self.fail
        self.deleted = True
        if self.server:
            self.server.emojis.remove(self)


class Server:
    def __init__(self, *emojis: Emoji) -> None:
        self.id = 1
        self.name = "Server"
        self.emojis = list(emojis)
        for emoji in emojis:
            emoji.server = self
        self.emoji_limit = 50
        self.fail: Exception | None = None

    def get_emoji(self, emoji_id: int) -> "Emoji | None":
        return next((e for e in self.emojis if e.id == emoji_id), None)

    async def create_custom_emoji(self, name, image, reason=None) -> Emoji:
        if self.fail:
            raise self.fail
        emoji = Emoji(900 + len(self.emojis), name)
        emoji.server = self
        self.emojis.append(emoji)
        return emoji


def buttons(view) -> list[discord.ui.Button]:
    return [c for c in view.walk_children() if isinstance(c, discord.ui.Button)]


def labels(view) -> list[str]:
    return [b.label for b in buttons(view)]


def freeze(moment):
    """The emote cog's clock at `moment`."""
    return patch("butterbot.features.emotes.cog.utcnow", lambda: moment)


def lasting_labels(view) -> list[str]:
    return [c.item.label for c in view.walk_children() if hasattr(c, "item")]


def menu(view) -> discord.ui.Select:
    return next(c for c in view.walk_children() if isinstance(c, discord.ui.Select))


REQUESTER = Person(1)
MOD = Person(2, manage=True)
CHANNEL = FakeChannel(5)


def interaction(user, server: Server) -> FakeInteraction:
    i = FakeInteraction(user, CHANNEL)
    i.guild = server
    return i


@pytest.fixture
def cog(db, monkeypatch):
    bot = FakeBot(db)
    bot.emojis = []  # custom emojis in the bot's servers
    bot.get_user = {REQUESTER.id: REQUESTER}.get
    bot.get_channel = {CHANNEL.id: CHANNEL}.get
    cog = Emotes(bot)

    async def download(url):
        return b"GIF89a"

    monkeypatch.setattr(cog, "_download", download)
    lasting.register(bot, views.ASK_KEY, cog._answer, "")  # as cog_load does
    return cog


class Posted:
    """A request as it was posted: its card, and its message for clicks."""

    def __init__(self, reply: dict, message_id: int) -> None:
        self.view, self.file, self.message_id = reply["view"], reply["file"], message_id

    def click(self, user, server, image: bytes | None = b"GIF89a") -> FakeInteraction:
        """A click on the request's message, which holds its image."""
        i = interaction(user, server)
        i.message = FakeMessage(self.message_id)

        async def read():
            return image

        i.message.attachments = [SimpleNamespace(read=read)] if image else []
        return i


async def submit(cog, server, emote="<:pog:123>", name=None) -> FakeInteraction:
    """/emote copy, then the form filled in and sent."""
    REQUESTER.dms.clear()
    await cog.steal_emote.callback(cog, opened := interaction(REQUESTER, server))
    form = opened.modals[0]
    fill(form, "source", emote or "")
    fill(form, "name", name or "")
    form.upload._values = []
    await form.on_submit(i := interaction(REQUESTER, server))
    return i


async def request(cog, server, emote="<:pog:123>", name=None) -> Posted:
    """A request posted: the card and its message."""
    [reply] = (await submit(cog, server, emote, name)).followups
    return Posted(reply, FakeInteraction.next_message_id)  # the followup's id


async def answer(posted: Posted, label: str, user, server) -> FakeInteraction:
    await press(posted.view, label, i := posted.click(user, server))
    return i


# ---------------- /emote copy ----------------


async def test_a_request_waits_for_a_moderator(cog):
    posted = await request(cog, Server())
    view = posted.view
    assert "Emoji request" in layout_text(view) and "`:pog:`" in layout_text(view)
    [gallery] = [
        c for c in view.walk_children() if isinstance(c, discord.ui.MediaGallery)
    ]
    assert gallery.items[0].media.url == "attachment://emoji.gif"
    assert posted.file.filename == "emoji.gif"  # the image rides on the message
    assert lasting_labels(view) == ["Approve", "Deny"]
    [saved] = await cog.requests.expired(utcnow() + timedelta(days=2))
    assert saved == posted.message_id  # kept for after a restart


async def test_approving_adds_the_emoji_and_tells_the_requester(cog):
    server = Server()
    posted = await request(cog, server, name="party")
    i = await answer(posted, "Approve", MOD, server)
    assert [e.name for e in server.emojis] == ["party"]
    card = redrawn(i)
    assert "Emoji added" in layout_text(card)
    assert "Slots left: Static 49/50" in layout_text(card)
    assert not card.is_dispatchable()  # nothing left to press
    assert REQUESTER.dms[-1].title.endswith("Emoji added")
    assert await cog.requests.take(posted.message_id) is None  # answered


async def test_discord_refusing_the_emoji_is_reported(cog):
    server = Server()
    server.fail = http_error("Maximum number of emojis reached", 400)
    posted = await request(cog, server)
    i = await answer(posted, "Approve", MOD, server)
    assert "Maximum number of emojis" in layout_text(redrawn(i))
    assert REQUESTER.dms[-1].title.endswith("Emoji not added")


async def test_a_request_whose_image_is_gone_says_so(cog):
    server = Server()
    posted = await request(cog, server)
    await press(posted.view, "Approve", i := posted.click(MOD, server, image=None))
    assert "image is gone" in layout_text(redrawn(i)) and server.emojis == []


async def test_a_dropped_connection_still_answers_the_request(cog):
    """The request is taken before the image is read: any failure must end
    with an answer on the card and a DM, not live buttons nobody can use."""
    server = Server()
    posted = await request(cog, server)
    i = posted.click(MOD, server)

    async def read():
        raise aiohttp.ClientConnectionError("reset")

    i.message.attachments = [SimpleNamespace(read=read)]
    await press(posted.view, "Approve", i)
    assert "Couldn't reach Discord" in layout_text(redrawn(i))
    assert REQUESTER.dms[-1].title.endswith("Emoji not added")


async def test_denying_tells_the_requester(cog):
    server = Server()
    posted = await request(cog, server)
    i = await answer(posted, "Deny", MOD, server)
    assert "Emoji denied" in layout_text(redrawn(i)) and server.emojis == []
    assert REQUESTER.dms[-1].title.endswith("Emoji denied")


async def test_only_moderators_can_answer(cog):
    server = Server()
    posted = await request(cog, server)
    n = await answer(posted, "Approve", Person(3), server)
    [refusal] = n.followups
    assert refusal["ephemeral"] and "Manage Emojis" in refusal["embed"].description
    assert server.emojis == [] and not n.original_edits
    await answer(posted, "Approve", MOD, server)  # still waiting for a mod
    assert len(server.emojis) == 1


async def test_a_second_moderator_cant_answer_again(cog):
    """Also after a restart: the request is taken from the table once."""
    server = Server()
    posted = await request(cog, server)
    await answer(posted, "Approve", MOD, server)
    second = await answer(posted, "Approve", Person(4, manage=True), server)
    assert len(server.emojis) == 1
    assert "already answered" in second.followups[0]["embed"].description


async def test_an_unanswered_request_expires(cog):
    posted = await request(cog, Server())
    await cog.expire_requests.coro(cog)  # nothing due yet
    assert CHANNEL.messages.get(posted.message_id) is None

    later = utcnow() + timedelta(seconds=views.REQUEST_TIMEOUT + 1)
    with freeze(later):
        await cog.expire_requests.coro(cog)
    [edit] = CHANNEL.messages[posted.message_id].edits
    assert "⏳ Emoji request expired" in layout_text(edit["view"])
    assert edit["allowed_mentions"] is NO_PINGS
    assert REQUESTER.dms[-1].title.endswith("Emoji request expired")
    assert await cog.requests.expired(later) == []


async def test_a_click_on_an_expired_request_closes_it(cog):
    """Expired before the hourly check: the click closes it."""
    server = Server()
    posted = await request(cog, server)
    later = utcnow() + timedelta(seconds=views.REQUEST_TIMEOUT + 1)
    with freeze(later):
        i = await answer(posted, "Approve", MOD, server)
    assert "expired" in layout_text(redrawn(i)) and server.emojis == []
    assert REQUESTER.dms[-1].title.endswith("Emoji request expired")


@pytest.mark.parametrize(
    "fail, text",
    [
        (EmoteError("The image is too big."), "too big"),
        (aiohttp.ClientError("boom"), "Couldn't download or read that image."),
    ],
)
async def test_a_bad_image_is_refused_privately(cog, monkeypatch, fail, text):
    async def download(url):
        raise fail

    monkeypatch.setattr(cog, "_download", download)
    [refusal] = (await submit(cog, Server())).followups
    assert refusal["ephemeral"] and text in refusal["embed"].description


async def test_copy_emoji_on_a_message_with_one_emoji_asks_right_away(cog):
    server = Server()
    message = SimpleNamespace(content="look <:pog:123>", reactions=[])
    await cog.copy_emoji_menu(i := interaction(REQUESTER, server), message)
    assert "`:pog:`" in layout_text(i.followups[0]["view"])


async def test_copy_emoji_with_several_lets_you_pick(cog):
    server = Server()
    reaction = SimpleNamespace(
        emoji=discord.PartialEmoji(name="wave", id=777777777777777777)
    )
    message = SimpleNamespace(
        content="<:pog:123123123123123123> <:pog:123123123123123123> "
        "<a:dance:456456456456456456>",
        reactions=[reaction, SimpleNamespace(emoji="👍")],
    )
    await cog.copy_emoji_menu(i := interaction(REQUESTER, server), message)
    [reply] = i.sent
    picker = reply["view"]
    assert reply["ephemeral"]
    assert [o.label for o in menu(picker).options] == ["pog", "dance", "wave"]
    await pick(
        picker, "<a:dance:456456456456456456>", c := interaction(REQUESTER, server)
    )
    assert "`:dance:`" in layout_text(c.followups[0]["view"])
    assert "Asked the moderators for" in layout_text(picker)


async def test_copy_emoji_on_a_message_without_one_is_refused(cog):
    message = SimpleNamespace(content="hi :smile:", reactions=[])
    await cog.copy_emoji_menu(i := interaction(REQUESTER, Server()), message)
    assert (
        i.sent[0]["ephemeral"] and "no custom emoji" in i.sent[0]["embed"].description
    )


# ---------------- /emote delete ----------------


async def delete(cog, server, emote=None, user=MOD) -> FakeInteraction:
    await cog.delete_emote.callback(cog, i := interaction(user, server), emote)
    return i


async def test_deleting_needs_manage_emojis(cog):
    server = Server(pog := Emoji(5, "pog"))
    [refusal] = (await delete(cog, server, "pog", user=REQUESTER)).sent
    assert refusal["ephemeral"] and not pog.deleted


@pytest.mark.parametrize("emote", ["pog", ":pog:", "5"])
async def test_delete_by_name_or_id_shows_the_picture(cog, emote):
    server = Server(pog := Emoji(5, "pog"))
    i = await delete(cog, server, emote)
    assert pog.deleted and i.deferred
    [reply] = i.followups
    assert (
        reply["embed"].title.endswith("Emoji deleted")
        and reply["file"].filename == "5.png"
    )


async def test_an_unknown_emoji_is_refused(cog):
    [refusal] = (await delete(cog, Server(Emoji(5, "pog")), "nope")).sent
    assert refusal["ephemeral"] and "isn't in this server" in (
        refusal["embed"].description
    )


async def test_a_failed_delete_is_reported_privately(cog):
    server = Server(pog := Emoji(5, "pog"))
    pog.fail = http_error("Missing Permissions")
    [refusal] = (await delete(cog, server, "pog")).followups
    assert refusal["ephemeral"] and "Missing Permissions" in (
        refusal["embed"].description
    )


async def test_without_a_name_it_opens_the_picker(cog):
    i = await delete(cog, Server(Emoji(5, "pog"), Emoji(6, "kek")))
    [reply] = i.sent
    assert isinstance(reply["view"], views.DeleteEmojiView)


async def test_a_server_without_emojis_says_so(cog):
    [refusal] = (await delete(cog, Server())).sent
    assert "no emojis" in refusal["embed"].description


async def test_autocomplete_matches_names(cog):
    server = Server(Emoji(5, "pog"), Emoji(6, "Pogchamp"), Emoji(7, "kek"))
    choices = await cog.emoji_autocomplete(interaction(MOD, server), "pog")
    assert [(c.name, c.value) for c in choices] == [("pog", "5"), ("Pogchamp", "6")]


# ---------------- the /emote delete panel ----------------


async def open_panel(cog, server) -> views.DeleteEmojiView:
    [reply] = (await delete(cog, server)).sent
    return reply["view"]


async def click(view, label, server) -> FakeInteraction:
    await press(view, label, i := interaction(MOD, server))
    return i


async def choose(view, emoji, server) -> None:
    await pick(view, str(emoji.id), interaction(MOD, server))


async def test_the_panel_lists_the_emojis_with_their_images(cog):
    server = Server(Emoji(5, "pog"), Emoji(6, "kek", animated=True))
    text = layout_text(await open_panel(cog, server))
    assert "<:pog:5> `pog`" in text
    assert "<a:kek:6> `kek`" in text


async def test_after_deleting_the_panel_comes_back_to_delete_another(cog):
    server = Server(pog := Emoji(5, "pog"), Emoji(6, "kek"))
    view = await open_panel(cog, server)
    await choose(view, pog, server)
    i = await click(view, "Delete", server)
    assert pog.deleted and not view.is_finished()
    [edit] = i.edits
    text = layout_text(view)
    assert "Deleted `:pog:`" in text and "<:kek:6> `kek`" in text
    assert "<:pog:5>" not in text
    assert "**Deleted (1)**" in text
    assert edit["attachments"][0].filename == "5.png"
    [picture] = [c for c in view.walk_children() if isinstance(c, discord.ui.Thumbnail)]
    assert picture.media.url == "attachment://5.png"
    assert [o.label for o in menu(view).options] == ["kek"]


async def test_deleting_the_last_emoji_closes_the_panel(cog):
    server = Server(pog := Emoji(5, "pog"))
    view = await open_panel(cog, server)
    await choose(view, pog, server)
    [edit] = (await click(view, "Delete", server)).edits
    assert view.is_finished() and buttons(view) == []
    assert "Deleted 1 emoji" in layout_text(view)
    [picture] = [c for c in view.walk_children() if isinstance(c, discord.ui.Thumbnail)]
    assert (
        picture.media.url
        == "attachment://5.png"
        == ("attachment://" + edit["attachments"][0].filename)
    )


async def test_a_page_emptied_by_deleting_goes_back_a_page(cog):
    server = Server(*(Emoji(100 + n, f"e{n:02}") for n in range(26)))
    view = await open_panel(cog, server)
    view.page = 1
    view.redraw()
    await choose(view, last := server.emojis[-1], server)
    await click(view, "Delete", server)
    assert last.deleted and view.page == 0 and view.pages == 1


async def test_an_emoji_deleted_elsewhere_is_dropped_from_the_list(cog):
    server = Server(pog := Emoji(5, "pog"), Emoji(6, "kek"))
    view = await open_panel(cog, server)
    await choose(view, pog, server)
    server.emojis.remove(pog)
    await click(view, "Delete", server)
    assert "already gone" in layout_text(view)
    assert [e.name for e in view.emojis] == ["kek"]


async def test_done_closes_the_panel_with_what_was_deleted(cog):
    server = Server(pog := Emoji(5, "pog"), Emoji(6, "kek"))
    view = await open_panel(cog, server)
    await choose(view, pog, server)
    await click(view, "Delete", server)
    [edit] = (await click(view, "Done", server)).edits
    assert view.is_finished() and buttons(view) == []
    assert edit["attachments"] == []  # the last deleted emoji's picture goes
    assert "Deleted 1 emoji" in layout_text(view) and "`:pog:`" in layout_text(view)


async def test_no_options_opens_a_form_that_requests_the_same_way(cog):
    from types import SimpleNamespace

    from tests.fakes import fill
    from tests.fakes import labels as form_labels

    server = Server()
    await cog.steal_emote.callback(cog, opened := interaction(REQUESTER, server))
    form = opened.modals[0]
    assert list(form_labels(form)) == [
        "Emoji or image link",
        "Or upload an image",
        "Name",
    ]
    form.upload._values = [
        SimpleNamespace(filename="party.png", url="https://cdn.example/party.png")
    ]
    fill(form, "source", "")
    fill(form, "name", "")
    await form.on_submit(sent := interaction(REQUESTER, server))
    view = sent.followups[0]["view"]
    assert "`:party:`" in layout_text(view)


async def test_an_empty_form_is_refused_privately(cog):
    from tests.fakes import fill

    server = Server()
    await cog.steal_emote.callback(cog, opened := interaction(REQUESTER, server))
    form = opened.modals[0]
    form.upload._values = []
    fill(form, "source", "")
    fill(form, "name", "")
    await form.on_submit(sent := interaction(REQUESTER, server))
    [reply] = sent.sent or sent.followups
    assert reply["ephemeral"] and "Give a custom emoji" in reply["embed"].description


async def test_a_file_discord_cant_read_still_ends_the_request(cog):
    """The request is taken before the emoji is made: every failure must still
    answer the card and the requester."""
    server = Server()

    async def not_an_image(name, image, reason=None):
        raise ValueError("Unsupported image type given")

    server.create_custom_emoji = not_an_image
    posted = await request(cog, server)
    i = await answer(posted, "Approve", MOD, server)
    assert "isn't an image Discord can use" in layout_text(redrawn(i))
    assert REQUESTER.dms[-1].title.endswith("Emoji not added")


async def test_a_request_that_cant_be_saved_takes_its_card_down(cog, monkeypatch):
    async def broken(request):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(cog.requests, "add", broken)
    deleted = []

    async def delete(self):
        deleted.append(self.id)

    monkeypatch.setattr(FakeMessage, "delete", delete)
    i = await submit(cog, Server())
    assert "Couldn't save your request" in i.followups[-1]["embed"].description
    assert len(deleted) == 1  # the request card


def bot_emojis(cog, *emojis, outside=()) -> None:
    """Custom emojis in the bot's servers: (name, id, server id). The
    requester is in every server but those `outside`."""

    def server(g):
        def get_member(user_id):
            return None if g in outside else SimpleNamespace(id=user_id)

        return SimpleNamespace(name=f"Server {g}", get_member=get_member)

    cog.bot.emojis = [
        SimpleNamespace(name=n, id=i, animated=False, guild_id=g, available=True,
                        guild=server(g))
        for n, i, g in emojis
    ]  # fmt: skip


async def test_copy_with_an_emoji_skips_the_form(cog):
    await cog.steal_emote.callback(
        cog, i := interaction(REQUESTER, Server()), "<:pog:123>", "party"
    )
    assert not i.modals
    assert "`:party:`" in layout_text(i.followups[0]["view"])


async def test_a_typed_name_from_another_server_is_copied(cog):
    bot_emojis(cog, ("wave", 77, 9))
    await cog.steal_emote.callback(
        cog, i := interaction(REQUESTER, Server()), "wave", None
    )
    assert "`:wave:`" in layout_text(i.followups[0]["view"])


async def test_a_typed_name_nobody_has_is_refused(cog):
    bot_emojis(cog, ("wave", 77, 9), ("wave", 78, 8))
    for typed in ("nope", "wave"):  # no emoji, or two: which one?
        i = interaction(REQUESTER, Server())
        await cog.steal_emote.callback(cog, i, typed, None)
        [refusal] = i.sent
        assert refusal["ephemeral"] and "suggestions" in refusal["embed"].description


async def test_a_name_without_an_emoji_is_refused(cog):
    await cog.steal_emote.callback(
        cog, i := interaction(REQUESTER, Server()), None, "x"
    )
    [refusal] = i.sent
    assert refusal["ephemeral"] and "leave both empty" in refusal["embed"].description
    assert not i.modals


async def test_suggestions_come_from_the_bots_other_servers(cog):
    bot_emojis(cog, ("pog", 1, 9), ("pogger", 2, 1), ("poggers", 3, 8))
    here = interaction(REQUESTER, Server())  # server 1
    choices = await cog.copy_autocomplete(here, "pog")
    assert [(c.name, c.value) for c in choices] == [
        ("pog (from Server 9)", "<:pog:1>"),
        ("poggers (from Server 8)", "<:poggers:3>"),
    ]  # pogger is already in this server


async def test_servers_the_requester_isnt_in_stay_private(cog):
    bot_emojis(cog, ("pog", 1, 9), ("pogsecret", 2, 7), outside={7})
    here = interaction(REQUESTER, Server())
    choices = await cog.copy_autocomplete(here, "pog")
    assert [c.name for c in choices] == ["pog (from Server 9)"]
    i = interaction(REQUESTER, Server())
    await cog.steal_emote.callback(cog, i, "pogsecret", None)
    assert i.sent[0]["ephemeral"] and not i.followups  # refused, not posted


async def test_a_capitalised_link_isnt_read_as_a_name(cog, monkeypatch):
    async def download(url):
        return b"GIF89a"

    monkeypatch.setattr(cog, "_download", download)
    i = interaction(REQUESTER, Server())
    await cog.steal_emote.callback(cog, i, "HTTPS://example.com/pog.png", "pog")
    assert "`:pog:`" in layout_text(i.followups[0]["view"])  # posted
