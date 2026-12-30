"""/emote delete: the picker with emoji images, and the deleted emoji's image."""

import discord
import pytest

from butterbot.features.emotes import views
from tests.fakes import layout_text


def emoji(i: int, animated: bool = False) -> discord.PartialEmoji:
    return discord.PartialEmoji(name=f"e{i:02}", id=1000 + i, animated=animated)


class FakeEmoji:
    def __init__(self, data: bytes | None = b"PNG", animated: bool = False) -> None:
        self.name, self.id, self.animated = "pog", 42, animated
        self.data, self.deleted = data, False
        end = "webp?animated=true" if animated else "png"
        self.url = f"https://cdn.discordapp.com/emojis/42.{end}"

    async def read(self) -> bytes:
        if self.data is None:
            raise discord.HTTPException(
                type("R", (), {"status": 404, "reason": ""})(), ""
            )
        return self.data

    async def delete(self, reason=None) -> None:
        self.deleted = True


def labels(view) -> list[str]:
    return [c.label for c in view.walk_children() if isinstance(c, discord.ui.Button)]


class User:
    mention = "<@1>"


async def test_picker_shows_emoji_images_in_pages():
    view = views.DeleteEmojiView(1, [emoji(i) for i in range(30)])
    view.redraw()
    [pick] = [c for c in view.walk_children() if isinstance(c, discord.ui.Select)]
    assert len(pick.options) == 25
    assert pick.options[0].emoji.id == 1000  # each option shows the emoji's image
    assert labels(view) == ["Previous", "Next", "Done"]
    assert "Page 1/2 • 30 emojis" in layout_text(view)


async def test_picking_shows_the_emoji_before_deleting():
    view = views.DeleteEmojiView(1, [emoji(1, animated=True)])
    view.chosen = view.emojis[0]
    view.redraw()
    assert "Delete :e01:?" in layout_text(view)
    [picture] = [c for c in view.walk_children() if isinstance(c, discord.ui.Thumbnail)]
    assert (
        picture.media.url == "https://cdn.discordapp.com/emojis/1001.webp?animated=true"
    )
    assert labels(view) == ["Delete", "Cancel"]


@pytest.mark.parametrize("animated, name", [(False, "42.png"), (True, "42.webp")])
async def test_deleted_embed_carries_the_emoji_image(animated, name):
    target = FakeEmoji(animated=animated)
    embed, image = await views.delete_emoji(target, User())
    assert target.deleted and image.filename == name  # named after its url
    assert embed.thumbnail.url == f"attachment://{name}"


async def test_deleted_embed_without_image_when_it_cant_be_read():
    target = FakeEmoji(data=None)
    embed, image = await views.delete_emoji(target, User())
    assert target.deleted and image is None and embed.thumbnail.url is None


async def test_delete_button_rechecks_the_permission():
    from types import SimpleNamespace

    from tests.fakes import FakeInteraction, FakeUser

    view = views.DeleteEmojiView(1, [emoji(1)])
    view.chosen = view.emojis[0]
    user = FakeUser(1)
    user.guild_permissions = SimpleNamespace(manage_emojis_and_stickers=False)
    i = FakeInteraction(user)
    await view._delete(i)
    assert i.sent[-1]["ephemeral"] and "Manage Emojis" in (
        i.sent[-1]["embed"].description
    )
    assert view.chosen is not None and not view.is_finished()


async def test_delete_picker_has_a_timer():
    """It deletes from the list it opened with, so it doesn't stay open."""
    view = views.DeleteEmojiView(1, [emoji(1)])
    assert view.timeout == views.DELETE_TIMEOUT == 300
