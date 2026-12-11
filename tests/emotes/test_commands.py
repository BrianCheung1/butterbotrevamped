"""/emote copy (the request, approve, deny, expiry) and /emote delete, run end
to end against a fake server."""

from types import SimpleNamespace

import aiohttp
import discord
import pytest

from butterbot.features.emotes import views
from butterbot.features.emotes.cog import Emotes
from butterbot.features.emotes.rules import EmoteError
from tests.fakes import FakeBot, FakeInteraction, FakeMessage, http_error, press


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

    async def read(self) -> bytes:
        return b"PNG"

    async def delete(self, reason=None) -> None:
        if self.fail:
            raise self.fail
        self.deleted = True


class Server:
    def __init__(self, *emojis: Emoji) -> None:
        self.id = 1
        self.emojis = list(emojis)
        self.emoji_limit = 50
        self.fail: Exception | None = None

    async def create_custom_emoji(self, name, image, reason=None) -> Emoji:
        if self.fail:
            raise self.fail
        emoji = Emoji(900 + len(self.emojis), name)
        self.emojis.append(emoji)
        return emoji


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


async def request(cog, server, emote="<:pog:123>", **kwargs):
    REQUESTER.dms.clear()
    await cog.steal_emote.callback(
        cog, i := interaction(REQUESTER, server), emote, **kwargs
    )
    return i


# ---------------- /emote copy ----------------


async def test_a_request_waits_for_a_moderator(cog):
    i = await request(cog, Server())
    [reply] = i.followups
    assert reply["embed"].title.endswith("Emoji request")
    assert reply["embed"].image.url == "https://cdn.discordapp.com/emojis/123.png"
    assert [c.label for c in reply["view"].children] == ["Approve", "Deny"]


async def test_approving_adds_the_emoji_and_tells_the_requester(cog):
    server = Server()
    view = (await request(cog, server, name="party")).followups[0]["view"]
    await press(view, "Approve", a := interaction(MOD, server))
    assert [e.name for e in server.emojis] == ["party"]
    assert a.edits[0]["embed"].title.endswith("Emoji added")
    assert "Slots left: Static 49/50" in a.edits[0]["embed"].footer.text
    assert REQUESTER.dms[-1].title.endswith("Emoji added")
    assert view.is_finished()


async def test_discord_refusing_the_emoji_is_reported(cog):
    server = Server()
    server.fail = http_error("Maximum number of emojis reached", 400)
    view = (await request(cog, server)).followups[0]["view"]
    await press(view, "Approve", a := interaction(MOD, server))
    assert "Maximum number of emojis" in a.edits[0]["embed"].description
    assert REQUESTER.dms[-1].title.endswith("Emoji not added")


async def test_denying_tells_the_requester(cog):
    server = Server()
    view = (await request(cog, server)).followups[0]["view"]
    await press(view, "Deny", d := interaction(MOD, server))
    assert d.edits[0]["embed"].title.endswith("Emoji denied") and server.emojis == []
    assert REQUESTER.dms[-1].title.endswith("Emoji denied")


async def test_only_moderators_can_answer(cog):
    server = Server()
    view = (await request(cog, server)).followups[0]["view"]
    assert not await view.interaction_check(n := interaction(Person(3), server))
    assert n.sent[0]["ephemeral"] and "Manage Emojis" in n.sent[0]["embed"].description


async def test_an_unanswered_request_expires(cog):
    view = (await request(cog, Server())).followups[0]["view"]
    view.message = FakeMessage()
    await view.on_timeout()
    assert view.message.edits[0]["embed"].title == "⏳ Emoji request expired"
    assert all(c.disabled for c in view.children)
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


async def test_nothing_to_copy_is_refused(cog):
    [refusal] = (await request(cog, Server(), emote=None)).followups
    assert refusal["ephemeral"]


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
