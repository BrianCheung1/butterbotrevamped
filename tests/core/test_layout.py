"""core.layout: V2 screens in the bot's style."""

import asyncio

import discord
import pytest

from butterbot.core import layout
from butterbot.core.layout import MAX_TEXT, OwnedLayout
from tests.fakes import FakeInteraction, FakeUser, layout_text, press


class Demo(OwnedLayout):
    def __init__(self, body: str = "hello") -> None:
        super().__init__(1, hint="Open your own.")
        self.body = body

    def draw(self) -> None:
        button = discord.ui.Button(label="Go")
        button.callback = self.show
        link = discord.ui.Button(label="Site", url="https://example.com")
        self.add_item(
            layout.card(
                layout.heading("Demo"),
                layout.text(self.body),
                layout.divider(),
                layout.small("two\nlines"),
                layout.row(button, link),
            )
        )


async def test_open_sends_a_layout_and_a_click_clears_any_old_embed():
    view = Demo()
    await view.open(i := FakeInteraction())
    assert i.sent[0] == {"view": view} and view.message is not None
    assert layout_text(view) == "## Demo\nhello\n-# two\n-# lines"

    view.body = "changed"
    await press(view, "Go", click := FakeInteraction())
    [edit] = click.edits
    assert (
        edit["embed"] is None and edit["content"] is None
    )  # an embed message can switch
    assert (
        "changed" in layout_text(view) and len(view.children) == 1
    )  # redrawn, not added


async def test_only_the_owner_can_use_it():
    view = Demo()
    assert await view.interaction_check(FakeInteraction(FakeUser(1)))
    assert not await view.interaction_check(i := FakeInteraction(FakeUser(2)))
    assert "aren't yours. Open your own." in i.sent[0]["embed"].description
    assert i.sent[0]["ephemeral"]


class Shared(Demo):
    """A screen others can copy, like a player's stats."""

    async def open_copy(self, interaction, pressed) -> bool:
        if self.body == "boom":
            raise RuntimeError("drawing failed")
        copy = Shared(f"for {interaction.user.id}")
        copy.owner_id = interaction.user.id
        await copy.open(interaction, ephemeral=True)
        return True


async def test_someone_else_gets_a_copy_when_the_screen_offers_one():
    view = Shared()
    view.redraw()
    other = FakeInteraction(FakeUser(2))
    assert not await view.interaction_check(other)  # the owner's isn't run
    [copy] = other.sent
    assert copy["ephemeral"] and layout_text(copy["view"]).startswith("## Demo\nfor 2")


async def test_a_copy_that_fails_says_so():
    from butterbot.core.views import COPY_FAILED

    view = Shared("boom")
    view.redraw()
    other = FakeInteraction(FakeUser(2))
    assert not await view.interaction_check(other)
    [refusal] = other.followups or other.sent
    assert refusal["ephemeral"] and refusal["embed"].description == COPY_FAILED


async def test_private_panels_are_forgotten_once_too_old_to_delete():
    from datetime import timedelta
    from unittest.mock import patch

    from butterbot.core.clock import utcnow
    from butterbot.core.views import PRIVATE, TOKEN_LIFE
    from tests.fakes import FakeMessage

    await PRIVATE.keep(2, "demo", Demo(), FakeMessage(1))
    later = utcnow() + TOKEN_LIFE + timedelta(seconds=1)
    with patch("butterbot.core.views.utcnow", lambda: later):
        await PRIVATE.keep(3, "demo", Demo(), FakeMessage(2))
    assert list(PRIVATE._latest) == [(3, "demo")]  # what the first held is let go


async def test_a_screen_switched_in_by_a_click_greys_out_on_timeout():
    view = Demo()
    await view.show(click := FakeInteraction())  # e.g. an embed panel's button
    await view.on_timeout()
    assert click.original_edits[-1]["view"] is view
    assert "attachments" not in click.edits[0]  # a chart on the message stays


async def test_timeout_greys_buttons_but_not_links():
    view = Demo()
    view.redraw()
    await view.on_timeout()  # no message: nothing to edit, no error
    buttons = {i.label: i.disabled for i in view.walk_children() if hasattr(i, "label")}
    assert buttons == {"Go": True, "Site": False}


def test_too_much_text_is_caught_before_discord_refuses_it():
    with pytest.raises(ValueError, match="too much text"):
        Demo("x" * MAX_TEXT).redraw()


async def test_after_a_defer_it_sends_and_redraws_through_the_followup():
    view = Demo()
    command = FakeInteraction()
    await command.response.defer()
    await view.open(command, ephemeral=True)
    [sent] = command.followups
    assert sent["view"] is view and sent["ephemeral"] and view.origin is command

    click = FakeInteraction()
    await click.response.defer()
    await view.show(click)
    [edit] = click.original_edits
    assert edit["embed"] is None and edit["view"] is view


async def test_a_layout_greys_out_even_if_asked_to_take_its_buttons_off():
    view = Demo()
    view.remove_on_timeout = True  # an OwnedView habit; a layout is the message
    await view.show(click := FakeInteraction())
    await view.close()
    assert click.original_edits[-1]["view"] is view


async def test_a_private_screen_greys_out_through_the_newest_click():
    view = Demo()
    await view.open(command := FakeInteraction(), ephemeral=True)
    assert view.message is None  # its webhook token would expire
    await press(view, "Go", click := FakeInteraction())
    await view.on_timeout()
    assert click.original_edits[-1]["view"] is view
    assert command.original_edits == []


def test_a_page_becomes_card_items():
    page = layout.Page(
        "Overview • This act",
        "📊",
        headline="Gold 2",
        body=[layout.block("Numbers", "```\nKD 1.2\n```")],
        footnote="Saved games",
    )
    top, rule, numbers, footer = layout.page_items(
        "Bob", page, "https://x.gg/r.png", "Gold 2 emblem"
    )
    # The heading, the page's name and its headline beside the picture
    assert isinstance(top, discord.ui.Section)
    assert (top.accessory.media.url, top.accessory.description) == (
        "https://x.gg/r.png",
        "Gold 2 emblem",
    )
    assert isinstance(rule, discord.ui.Separator)
    assert layout_text([top, numbers, footer]) == (
        "## 📊 Bob\n-# Overview • This act\nGold 2\n"
        "**Numbers**\n```\nKD 1.2\n```\n-# Saved games"
    )
    # No picture: the top is plain text; no body: no line under it
    assert [type(i) for i in layout.page_items("Bob", layout.Page("Games", "🎲"))] == [
        discord.ui.TextDisplay
    ]


def test_text_too_long_for_a_card_is_cut_from_its_longest_part():
    parts = layout.fit(["short", "a" * 3000, "b" * 3000], MAX_TEXT)
    assert sum(map(len, parts)) <= MAX_TEXT
    assert parts[0] == "short"  # only the long parts are cut
    assert all(p.endswith("…") for p in parts[1:])


async def test_update_redraws_onto_the_message_and_stays_grey_after_timeout():
    view = Demo()
    await view.open(FakeInteraction())
    view.body = "more loaded"
    await view.update()
    assert "more loaded" in layout_text(view.message.edits[-1]["view"])
    assert view.message.edits[-1]["embed"] is None  # an embed message switches
    view.stop()  # timed out
    await view.update()
    go = next(i for i in view.walk_children() if getattr(i, "label", "") == "Go")
    assert go.disabled


async def test_update_stops_quietly_when_the_message_was_deleted():
    from types import SimpleNamespace

    from tests.fakes import FakeMessage

    class Deleted(FakeMessage):
        async def edit(self, **kwargs):
            raise discord.NotFound(SimpleNamespace(status=404, reason="x"), "gone")

    view = Demo()
    await view.open(FakeInteraction())
    view.message = Deleted()
    await view.update()  # no error: someone deleted it while it loaded
    assert view.gone and view.is_finished()
    await view.update()  # later background redraws do nothing


def disabled(view) -> bool:
    return next(
        i for i in view.walk_children() if getattr(i, "label", "") == "Go"
    ).disabled


class Lasting(Demo):
    def __init__(self) -> None:
        OwnedLayout.__init__(self, 1, timeout=None)  # until the bot stops
        self.body = "hello"


async def test_panels_with_no_timer_grey_out_the_least_used_past_the_limit():
    from butterbot.core.views import PANELS

    PANELS.limit = 2
    first, second = Lasting(), Lasting()
    for view in (first, second):
        await view.open(FakeInteraction())
    assert await first.interaction_check(FakeInteraction(FakeUser(1)))  # used
    third = Lasting()  # past the limit: second, the least used, goes
    await third.open(FakeInteraction())
    await asyncio.gather(*PANELS._closing)
    assert second.is_finished() and disabled(second)
    assert second.message.edits[-1]["view"] is second  # greyed on its message
    assert not first.is_finished() and not third.is_finished()


async def test_timed_panels_dont_count_toward_the_limit():
    from butterbot.core.views import PANELS

    PANELS.limit = 1
    timed = Demo()
    await timed.open(FakeInteraction())
    await Lasting().open(FakeInteraction())
    assert not timed.is_finished()  # it greys out on its own timer


async def test_an_unlimited_panel_is_never_pushed_out_but_greys_out_on_stop():
    """The music player (limited = False): opening others can't grey it out."""
    from butterbot.core.views import PANELS

    class Unlimited(Lasting):
        limited = False

    PANELS.limit = 1
    player = Unlimited()
    await player.open(FakeInteraction())
    others = [Lasting(), Lasting()]
    for view in others:
        await view.open(FakeInteraction())
    await asyncio.gather(*PANELS._closing)
    assert not player.is_finished()
    assert others[0].is_finished() and not others[1].is_finished()
    await PANELS.close_all()
    assert player.is_finished() and disabled(player)


async def test_every_open_panel_greys_out_when_the_bot_stops():
    from butterbot.core.views import PANELS

    views = [Demo(), Lasting()]
    for view in views:
        await view.open(FakeInteraction())
    await PANELS.close_all()
    assert all(v.is_finished() and disabled(v) for v in views)


async def test_an_expired_token_greys_out_through_the_channel():
    from tests.fakes import FakeMessage, http_error

    class Expired(FakeMessage):
        async def edit(self, **kwargs):
            raise http_error(status=401)

    channel_message = FakeMessage(9)

    class Channel:
        def get_partial_message(self, message_id):
            assert message_id == 9
            return channel_message

    view = Demo()
    view.redraw()
    view.message = Expired(9)
    view.message.channel = Channel()
    await view.close()
    assert channel_message.edits[-1]["view"] is view


async def test_a_panel_that_only_kept_its_interaction_greys_out_by_message_id():
    """Paged lists keep only the command's interaction; once its token has
    run out, the id discord.py filed the view under finds the message."""
    from tests.fakes import FakeMessage, http_error

    channel_message = FakeMessage(12)

    class Channel:
        def get_partial_message(self, message_id):
            assert message_id == 12
            return channel_message

    class Expired(FakeInteraction):
        async def edit_original_response(self, **kwargs):
            raise http_error(status=401)

    origin = Expired()
    origin.channel = Channel()
    view = Demo()
    view.redraw()
    view.origin, view._cache_key = origin, 12  # as discord.py sets it
    await view.close()
    assert channel_message.edits[-1]["view"] is view


async def test_a_deleted_message_isnt_tried_again_through_the_channel():
    """Only a token that ran out is worth the channel edit: at shutdown each
    extra request eats into the few seconds the bot waits."""
    from tests.fakes import FakeMessage, http_error

    class Deleted(FakeMessage):
        async def edit(self, **kwargs):
            raise http_error(status=404)  # Unknown Message, not Unknown Webhook

    class Channel:
        def get_partial_message(self, message_id):
            raise AssertionError("no second request")

    view = Demo()
    view.redraw()
    view.message = Deleted(9)
    view.message.channel = Channel()
    await view.close()  # no error, no channel edit


def test_a_panel_built_but_never_sent_is_let_go():
    import gc

    from butterbot.core.views import PANELS

    Lasting()  # its command failed before sending it
    gc.collect()
    assert len(PANELS._open) == 0


async def test_an_old_panel_goes_straight_to_the_channel():
    """Past 15 minutes the token is surely gone: one request, not a refused
    one first (shutdown edits share each channel's rate limit)."""
    from datetime import timedelta

    from butterbot.core.clock import utcnow
    from tests.fakes import FakeMessage

    channel_message = FakeMessage(12)

    class Channel:
        def get_partial_message(self, message_id):
            return channel_message

    class Old(FakeInteraction):
        async def edit_original_response(self, **kwargs):
            raise AssertionError("the token was tried")

    origin = Old()
    origin.channel, origin.created_at = Channel(), utcnow() - timedelta(minutes=20)
    view = Demo()
    view.redraw()
    view.origin, view._cache_key = origin, 12
    await view.close()
    assert channel_message.edits[-1]["view"] is view


async def test_an_old_reply_is_edited_through_the_newest_click(monkeypatch):
    """A panel kept the command's reply (its token gone after 15 minutes) but
    was clicked since: the click's token still works, so it's used."""
    from datetime import timedelta

    from butterbot.core import views
    from butterbot.core.clock import utcnow
    from tests.fakes import FakeMessage

    monkeypatch.setattr(views, "_by_token", lambda message: True)
    reply = FakeMessage(12)
    reply.created_at = utcnow() - timedelta(minutes=20)

    async def expired(**kwargs):
        raise AssertionError("the old reply's token was tried")

    reply.edit = expired
    click = FakeInteraction()
    click.created_at = utcnow() - timedelta(minutes=1)
    view = Demo()
    view.redraw()
    view.message, view.origin = reply, click
    await view.close()
    assert click.original_edits[-1]["view"] is view


def test_a_button_that_cant_be_pressed_is_grey():
    """A dimmed blue or green button still looks pressable: greyed out is grey."""
    from butterbot.core import layout

    off = layout.button("Split", None, style=discord.ButtonStyle.primary)
    on = layout.button("Hit", Demo().draw, style=discord.ButtonStyle.primary)
    assert off.disabled and off.style == discord.ButtonStyle.secondary
    assert not on.disabled and on.style == discord.ButtonStyle.primary
    link = layout.button("Tracker.gg", url="https://tracker.gg")  # no callback
    assert not link.disabled and link.style == discord.ButtonStyle.link


async def test_a_click_waits_for_a_background_redraw_to_reach_discord():
    """Background work (update) and a click never redraw at once: Discord
    would show one drawing's buttons while the bot listens for the other's,
    and every later click would go unanswered."""
    from tests.fakes import FakeMessage

    order = []

    class Slow(FakeMessage):
        def __init__(self) -> None:
            super().__init__()
            self.go = asyncio.Event()

        async def edit(self, **kwargs) -> None:
            await self.go.wait()
            order.append("update")

    view = Demo()
    view.message = slow = Slow()
    background = asyncio.create_task(view.update())
    await asyncio.sleep(0)  # drawn, its edit on the way
    click = FakeInteraction()
    clicked = asyncio.create_task(view.show(click))
    await asyncio.sleep(0)
    assert click.edits == []  # waits for the update to land
    slow.go.set()
    await asyncio.gather(background, clicked)
    order.append("click" if click.edits else "missing")
    assert order == ["update", "click"]


def test_tables_and_icon_rows_are_spotted():
    # Neither goes beside a picture: there it gets two thirds of the width
    assert layout.is_table("```\nAscent  3\n```")
    assert not layout.is_table("Best **Ascent** • 3 games")


def test_spotting_a_table_is_quick_on_a_long_word():
    # A nested repeat in the pattern once froze the bot on a long link.
    import time

    start = time.monotonic()
    assert not layout.is_table("https://tracker.gg/valorant/profile/" + "x" * 5000)
    assert time.monotonic() - start < 0.5


def discord_error(kind, code: int):
    response = type("R", (), {"status": 404, "reason": "Not Found"})()
    return kind(response, {"code": code, "message": "Unknown interaction"})


async def test_a_click_answered_too_late_still_redraws_the_message():
    # Discord drops a click not answered within 3 s. The redraw's new items
    # must still reach the message, or every later click is dropped too.
    view = Demo()
    await view.open(FakeInteraction())
    view.body = "picked"
    late = FakeInteraction()

    async def too_late(**kwargs):
        raise discord_error(discord.NotFound, layout.UNKNOWN_INTERACTION)

    late.response.edit_message = too_late
    await press(view, "Go", late)
    assert "picked" in layout_text(view.message.edits[-1]["view"])
    assert view.origin is not late  # its token never worked


async def test_other_click_errors_still_show():
    view = Demo()
    await view.open(FakeInteraction())
    gone = FakeInteraction()

    async def deleted(**kwargs):
        raise discord_error(discord.NotFound, 10008)  # Unknown message

    gone.response.edit_message = deleted
    with pytest.raises(discord.NotFound):
        await press(view, "Go", gone)


# ---------------- Private panels replace the last one (decision 0013) ----------------


class OtherKind(Demo):
    pass


def owned(kind=None, user=7):
    """A panel of class `kind` (Demo) for this person."""
    panel = (kind or Demo)()
    panel.owner_id = user
    return panel


async def open_private(panel, user=7):
    await panel.open(i := FakeInteraction(FakeUser(user)), ephemeral=True)
    return await i.original_response()


async def test_opening_a_private_panel_again_deletes_the_last_one():
    first = await open_private(old := owned())
    second = await open_private(owned())
    assert first.deleted and not second.deleted
    assert old.is_finished()  # it won't try to grey out a deleted message


async def test_other_kinds_people_and_public_panels_are_left_alone():
    mine = await open_private(owned())
    await open_private(owned(OtherKind))  # another kind
    await open_private(owned(user=8), user=8)  # someone else
    await owned().open(FakeInteraction(FakeUser(7)))  # public: never replaces
    assert not mine.deleted


async def test_panels_sharing_a_kind_replace_each_other():
    class Search(Demo):
        private_kind = "movies"

    class Card(Demo):
        private_kind = "movies"

    search = await open_private(owned(Search))
    await open_private(owned(Card))
    assert search.deleted


async def test_an_old_panel_that_cant_be_deleted_is_left():
    from tests.fakes import http_error

    first = await open_private(owned())

    async def too_old():
        raise http_error("Unknown Webhook", 404, discord.NotFound)

    first.delete = too_old
    await open_private(owned())  # no error: the new one still opens
