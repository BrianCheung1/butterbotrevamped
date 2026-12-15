"""The shared pager's buttons."""

from types import SimpleNamespace

import discord

from butterbot.core.embeds import info
from butterbot.core.pagination import (
    LastingChoice,
    LastingPage,
    PaginatedView,
    forget,
    lasting,
    lasting_view,
    page_buttons,
)
from tests.fakes import FakeInteraction


class Numbers(PaginatedView):
    def generate_embed(self) -> discord.Embed:
        return info(f"Page {self.page + 1}")


def labels(view) -> list[str]:
    return [str(c.emoji) for c in view.children]


async def test_short_lists_get_previous_and_next_only():
    view = Numbers(list(range(15)), None, entries_per_page=10)
    assert labels(view) == ["◀️", "▶️"]
    assert view.prev_button.disabled and not view.next_button.disabled


async def test_long_lists_get_first_and_last_too():
    view = Numbers(list(range(50)), None, entries_per_page=10)
    assert labels(view) == ["⏮️", "◀️", "▶️", "⏭️"]
    assert view.max_page == 4


async def test_set_data_goes_back_to_the_first_page():
    view = Numbers(list(range(50)), None, entries_per_page=10)
    view.page = 3
    view.set_data(list(range(5)))
    assert (view.page, view.max_page) == (0, 0)
    assert view.next_button.disabled and view.last_button.disabled


async def test_page_buttons_turn_and_stop_at_the_ends():
    turned = []

    async def go(interaction, page):
        turned.append(page)

    prev, nxt = page_buttons(0, 3, go, row=1)
    assert (prev.label, nxt.label) == ("Previous", "Next")
    assert prev.disabled and not nxt.disabled and nxt.row == 1
    await nxt.callback(None)
    assert turned == [1]
    prev, nxt = page_buttons(2, 3, go)
    assert not prev.disabled and nxt.disabled
    await prev.callback(None)
    assert turned == [1, 1]


# ---------------- Lasting pages ----------------


def lasting_ids(view) -> list[tuple[str, bool]]:
    return [(c.custom_id, c.item.disabled) for c in view.children]


def test_a_lasting_view_has_previous_and_next_only_with_more_pages():
    assert lasting_view("b", "x", 0, 1).children == []
    assert lasting_ids(lasting_view("b", "x", 0, 3)) == [
        ("lp:b:x:0:p", True),
        ("lp:b:x:1:n", False),
    ]
    assert lasting_ids(lasting_view("b", "x", 2, 3)) == [
        ("lp:b:x:1:p", False),
        ("lp:b:x:2:n", True),  # never the same id as Previous
    ]
    assert lasting_view("b", "x", 0, 3).timeout is None


async def test_a_lasting_button_is_rebuilt_from_its_id():
    button = LastingPage("b", "x", 4, "n")
    match = LastingPage.__discord_ui_compiled_template__.fullmatch(button.custom_id)
    again = await LastingPage.from_custom_id(None, button.item, match)
    assert (again.key, again.arg, again.page) == ("b", "x", 4)
    assert again.item.label == "Next"


async def test_a_click_draws_the_page_from_the_renderer():
    drawn = []

    async def render(interaction, arg, page):
        drawn.append((arg, page))
        return info(f"{arg} page {page + 1}"), lasting_view("demo", arg, page, 3)

    registered = set()
    bot = SimpleNamespace(add_dynamic_items=lambda *items: registered.update(items))
    lasting(bot, "demo", render)
    assert registered == {LastingPage, LastingChoice}

    await LastingPage("demo", "gold", 2, "n").callback(i := FakeInteraction())
    assert drawn == [("gold", 2)]
    assert i.deferred and i.original_edits[-1]["embed"].title == "gold page 3"

    menu = LastingChoice("demo", [discord.SelectOption(label="Silver", value="silver")])
    i = FakeInteraction()
    i.data["values"] = ["silver"]
    await menu.callback(i)
    assert drawn[-1] == ("silver", 0)  # a new choice opens its first page


async def test_an_unknown_board_is_refused_privately():
    await LastingPage("gone", "", 1, "n").callback(i := FakeInteraction())
    [refusal] = i.sent
    assert refusal["ephemeral"] and "Run the command" in refusal["embed"].description


async def test_a_forgotten_board_is_refused():
    async def render(interaction, arg, page):
        raise AssertionError("an unloaded cog must not draw")

    lasting(SimpleNamespace(add_dynamic_items=lambda *items: None), "old", render)
    forget("old")
    await LastingPage("old", "", 1, "n").callback(i := FakeInteraction())
    assert i.sent[0]["ephemeral"]


async def test_a_page_that_fails_to_draw_is_refused_privately():
    async def render(interaction, arg, page):
        raise RuntimeError("database is locked")

    lasting(SimpleNamespace(add_dynamic_items=lambda *items: None), "flaky", render)
    await LastingPage("flaky", "", 1, "n").callback(i := FakeInteraction())
    [refusal] = i.followups
    assert refusal["ephemeral"] and "Try again" in refusal["embed"].description
    assert i.original_edits == []  # the post stays as it was
