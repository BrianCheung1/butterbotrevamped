"""/emote copy (the request, approve, deny, expiry) and /emote delete, run end
to end against a fake server."""

from types import SimpleNamespace

import aiohttp
import discord
import pytest

from butterbot.features.emotes import views
from butterbot.features.emotes.cog import Emotes
from butterbot.features.emotes.rules import EmoteError
from tests.fakes import (
    FakeBot,
    FakeInteraction,
    FakeMessage,
    fill,
    http_error,
    layout_text,
    pick,
    press,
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


def menu(view) -> discord.ui.Select:
    return next(c for c in view.walk_children() if isinstance(c, discord.ui.Select))


REQUESTER = Person(1)
MOD = Person(2, manage=True)


def interaction(user, server: Server) -> FakeInteraction:
    i = FakeInteraction(user)
    i.guild = server
    return i


@pytest.fixture
def cog(db, monkeypatch):
    cog = Emotes(FakeBot(db))

    async def download(url):
        return b"GIF89a"

    monkeypatch.setattr(cog, "_download", download)
    return cog


async def request(cog, server, emote="<:pog:123>", name=None):
    """/emote copy, then the form filled in and sent."""
    REQUESTER.dms.clear()
    await cog.steal_emote.callback(cog, opened := interaction(REQUESTER, server))
    form = opened.modals[0]
    fill(form, "source", emote or "")
    fill(form, "name", name or "")
    form.upload._values = []
    await form.on_submit(i := interaction(REQUESTER, server))
    return i


# ---------------- /emote copy ----------------


async def test_a_request_waits_for_a_moderator(cog):
    i = await request(cog, Server())
    [reply] = i.followups
    view = reply["view"]
    assert "Emoji request" in layout_text(view) and "`:pog:`" in layout_text(view)
    [gallery] = [
        c for c in view.walk_children() if isinstance(c, discord.ui.MediaGallery)
    ]
    assert gallery.items[0].media.url == "https://cdn.discordapp.com/emojis/123.png"
    assert labels(view) == ["Approve", "Deny"]


async def test_approving_adds_the_emoji_and_tells_the_requester(cog):
    server = Server()
    view = (await request(cog, server, name="party")).followups[0]["view"]
    await press(view, "Approve", interaction(MOD, server))
    assert [e.name for e in server.emojis] == ["party"]
    assert "Emoji added" in layout_text(view)
    assert "Slots left: Static 49/50" in layout_text(view)
    assert all(b.disabled for b in buttons(view))
    assert REQUESTER.dms[-1].title.endswith("Emoji added")
    assert view.is_finished()


async def test_discord_refusing_the_emoji_is_reported(cog):
    server = Server()
    server.fail = http_error("Maximum number of emojis reached", 400)
    view = (await request(cog, server)).followups[0]["view"]
    await press(view, "Approve", interaction(MOD, server))
    assert "Maximum number of emojis" in layout_text(view)
    assert REQUESTER.dms[-1].title.endswith("Emoji not added")


async def test_denying_tells_the_requester(cog):
    server = Server()
    view = (await request(cog, server)).followups[0]["view"]
    await press(view, "Deny", interaction(MOD, server))
    assert "Emoji denied" in layout_text(view) and server.emojis == []
    assert REQUESTER.dms[-1].title.endswith("Emoji denied")


async def test_only_moderators_can_answer(cog):
    server = Server()
    view = (await request(cog, server)).followups[0]["view"]
    await press(view, "Approve", n := interaction(Person(3), server))
    assert n.sent[0]["ephemeral"] and "Manage Emojis" in n.sent[0]["embed"].description
    assert server.emojis == [] and not view.is_finished()


async def test_a_second_moderator_cant_answer_again(cog):
    server = Server()
    view = (await request(cog, server)).followups[0]["view"]
    approve = next(b for b in buttons(view) if b.label == "Approve")
    first, second = (
        interaction(MOD, server),
        interaction(Person(4, manage=True), server),
    )
    await approve.callback(first)
    await approve.callback(second)  # clicked before the first answer redrew
    assert len(server.emojis) == 1
    assert "already answered" in second.sent[0]["embed"].description


async def test_an_unanswered_request_expires(cog):
    view = (await request(cog, Server())).followups[0]["view"]
    view.message = FakeMessage()
    await view.on_timeout()
    assert view.message.edits[0]["view"] is view
    assert "⏳ Emoji request expired" in layout_text(view)
    assert all(b.disabled for b in buttons(view))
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
    [refusal] = (await request(cog, Server())).followups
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
