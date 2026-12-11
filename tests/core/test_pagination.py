"""The shared pager's buttons."""

import discord

from butterbot.core.embeds import info
from butterbot.core.pagination import PaginatedView, page_buttons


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
