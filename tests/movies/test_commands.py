"""Add a movie (search, pick, save, back) and the movie board,
run end to end with a fake movie database."""

from datetime import UTC, datetime
from types import SimpleNamespace

import discord
import pytest

from butterbot.features.movies.api import Movie, MovieNotFound, OmdbUnavailable
from butterbot.features.movies.api import SearchResult as Result
from butterbot.features.movies.cog import Movies
from butterbot.features.movies.views import MovieBoard
from tests.fakes import (
    FakeBot,
    FakeChannel,
    FakeInteraction,
    FakeMessage,
    FakeUser,
    choose,
    fill,
    http_error,
    layout_text,
    pick,
    press,
)

RESULTS = [Result("tt1", "Alien", "1979"), Result("tt2", "Aliens", "1986")]


def movie(imdb_id="tt1", title="Alien", poster="https://img/alien.jpg") -> Movie:
    return Movie(
        imdb_id, title, "1979", "117 min", "Horror", "Ridley Scott",
        "Sigourney Weaver", "In space, no one can hear you scream.", poster, "8.5",
    )  # fmt: skip


class FakeOmdb:
    """The movie database: `search` answers with `results`, or raises `error`."""

    configured = True

    def __init__(self, results=RESULTS, error=None) -> None:
        self.results = results
        self.error = error

    async def search(self, title):
        if self.error:
            raise self.error
        return self.results

    async def find(self, text):
        return await self.search(text)

    async def details(self, imdb_id):
        if self.error:
            raise self.error
        return movie(imdb_id, next(r.title for r in RESULTS if r.imdb_id == imdb_id))

    async def close(self):
        pass


@pytest.fixture
def cog(db):
    cog = Movies(FakeBot(db))
    cog.api = FakeOmdb()
    return cog


def in_server(user=None) -> FakeInteraction:
    i = FakeInteraction(user or FakeUser(7, "Ripley"))
    i.guild_id = 1
    i.guild = SimpleNamespace(id=1, name="Nostromo")
    return i


async def search(cog, title="alien"):
    await cog._search(i := in_server(), title)  # the Add a movie form
    return i


# ---------------- Add a movie ----------------


async def test_searching_shows_results_to_pick_from(cog):
    i = await search(cog)
    assert i.deferred
    [reply] = i.followups
    view = reply["view"]
    assert "**Alien** (1979)" in layout_text(view) and view.owner_id == 7
    [card] = [c for c in view.children if isinstance(c, discord.ui.Container)]
    assert any(isinstance(c, discord.ui.Select) for c in card.walk_children())


async def test_pick_save_and_back(cog):
    view = (await search(cog)).followups[0]["view"]
    await pick(view, "tt1", p := in_server())
    assert p.deferred  # OMDb can be slow: answered first
    card = layout_text(view)
    assert card.startswith("## 🎬 Alien")
    assert "⭐ IMDb **8.5/10** • 🎥 Ridley Scott" in card
    [thumb] = [c for c in view.walk_children() if isinstance(c, discord.ui.Thumbnail)]
    assert thumb.media.url == "https://img/alien.jpg"

    await save_picked(view, s := in_server())
    assert "Saved by" in layout_text(view) and s.edits
    assert [m.title for m in await cog.repo.for_guild(1)] == ["Alien"]
    saved = next(c for c in view.walk_children() if getattr(c, "label", "") == "Saved")
    assert saved.disabled

    await press(view, "Back to results", in_server())
    assert layout_text(view).startswith("## 🎬 Results for")
    await pick(view, "tt1", in_server())
    await save_picked(view, in_server())
    assert "Already on this server's list" in layout_text(view)
    assert len(await cog.repo.for_guild(1)) == 1


async def test_a_movie_that_fails_to_load_is_refused_privately(cog):
    view = (await search(cog)).followups[0]["view"]
    cog.api.error = OmdbUnavailable("down")
    await pick(view, "tt1", p := in_server())
    [refusal] = p.sent or p.followups
    text = refusal["embed"].description
    assert refusal["ephemeral"] and "Couldn't load that movie" in text
    assert "isn't responding" in text and "down" not in text  # no raw error


@pytest.mark.parametrize(
    "error, text",
    [
        (MovieNotFound("none"), "No movies found for **zzz**. Check the spelling"),
        (OmdbUnavailable("down"), "isn't responding"),
        (None, "No movies found for **zzz**"),  # an empty answer
    ],
)
async def test_nothing_found_offers_search_again(cog, error, text):
    cog.api.error = error
    if error is None:
        cog.api.results = []
    [reply] = (await search(cog, "zzz")).followups
    picker = reply["view"]
    assert reply["ephemeral"] and text in layout_text(picker)
    cog.api.error, cog.api.results = None, RESULTS
    await press(picker, "Search again", p := in_server())
    [form] = p.modals
    fill(form, "title_input", "alien")
    await form.on_submit(f := in_server())
    assert f.deferred and "**Alien** (1979)" in layout_text(picker)
    assert "No movies found" not in layout_text(picker)


async def test_search_again_from_a_movie_card(cog):
    picker = (await search(cog)).followups[0]["view"]
    await pick(picker, "tt1", in_server())
    await press(picker, "Search again", p := in_server())
    cog.api.results = [Result("tt2", "Aliens", "1986")]
    fill(p.modals[0], "title_input", "aliens")
    await p.modals[0].on_submit(in_server())
    text = layout_text(picker)
    assert "Results for “aliens”" in text and "Alien** (1979)" not in text


def test_a_card_without_extras_still_reads_well():
    from butterbot.core.layout import Still
    from butterbot.features.movies.views import movie_items

    bare = Movie("tt9", "Unknown", None, None, None, None, None, None, None, None)
    assert layout_text(Still(*movie_items(bare))) == "## 🎬 Unknown\nNo plot available."


# ---------------- the board and its private cards ----------------


class Perms:
    def __init__(self, mod: bool) -> None:
        self.moderate_members = mod


def member(user_id=7, name="Ripley", mod=False) -> FakeInteraction:
    """Someone in the server who can (or can't) time out members."""
    i = in_server(FakeUser(user_id, name))
    seat = SimpleNamespace(guild_permissions=Perms(mod))
    i.guild = SimpleNamespace(id=1, name="Nostromo", get_member=lambda _id: seat)
    i.client = SimpleNamespace(owner_ids=set())
    i.channel_id = 55
    return i


async def save(cog, n: int, by=(7, "Ripley"), **details) -> None:
    for k in range(n):
        film = Movie(
            f"tt{k}", f"Movie {k:02}", details.get("year", "2000"), None, None,
            None, None, details.get("plot"), None, None,
        )  # fmt: skip
        await cog.repo.add(1, film, *by)


@pytest.fixture
def channel(cog):
    """The channel the board is posted in, found by the bot."""
    here = FakeChannel(55)
    cog.bot.get_channel = lambda channel_id: here if channel_id == 55 else None
    return here


async def post_board(cog, who=None):
    await cog.board.callback(cog, i := who or member(mod=True))
    [reply] = i.sent
    message = await i.original_response()
    return reply["view"], message.id


def board_edits(channel, message_id):
    return channel.get_partial_message(message_id).edits


async def card(cog, imdb_id="tt0", who=None, board=None):
    """A movie's private card, opened from the board's menu."""
    if board is None:
        board, _ = await post_board(cog)
    await pick(board, imdb_id, i := who or member())
    [reply] = i.sent or i.followups
    assert reply["ephemeral"]
    return reply["view"]


async def save_picked(picker, who, note=""):
    """Press Save to server list and send its form with `note`."""
    await press(picker, "Save to server list", i := in_server())
    [form] = i.modals
    fill(form, "note", note)
    await form.on_submit(who)


async def rate(view, score, who):
    """Rate through the Rate & comment (or Edit rating) form, no comment."""
    name = "Edit rating" if "Edit rating" in labels(view) else "Rate & comment"
    await press(view, name, i := in_server(who.user))
    [form] = i.modals
    choose(form, "score", score)
    fill(form, "comment", "")
    await form.on_submit(who)


def labels(view) -> list[str]:
    return [getattr(c, "label", "") for c in view.walk_children()]


async def test_the_board_shows_what_to_watch_and_what_was_watched(cog, channel):
    await save(cog, 12)
    await cog.repo.set_watched(1, "tt11", datetime(2026, 12, 1, tzinfo=UTC), 7, "R")
    await cog.repo.review(1, "tt11", 8, "Dallas", 9, None)
    board, message_id = await post_board(cog)
    text = layout_text(board)
    assert "## 🎬 Nostromo's movies" in text and "🍿 To watch (11)" in text
    assert "**[Movie 04]" in text and "Movie 05" not in text  # five a section
    assert "✅ Watched (1)" in text and "⭐ 9.0 (1 rating)" in text
    assert [b.message_id for b in await cog.repo.boards(1)] == [message_id]
    assert {"Pick for tonight", "Add a movie"} <= set(labels(board))
    assert "Full list" not in labels(board)  # the board is the full list


async def test_posting_again_moves_the_board(cog, channel):
    _, first = await post_board(cog)
    _, second = await post_board(cog)
    assert channel.get_partial_message(first).deleted
    assert [b.message_id for b in await cog.repo.boards(1)] == [second]


def test_anyone_posts_a_board():
    from butterbot.features.movies.cog import Movies

    assert Movies.board.checks == []


async def test_an_empty_board_says_how_to_add_one(cog, channel):
    board, _ = await post_board(cog)
    assert "Press **Add a movie**" in layout_text(board)
    assert not any(isinstance(c, discord.ui.Select) for c in board.walk_children())


async def test_anyone_can_rate_any_time_and_the_board_updates(cog, channel):
    await save(cog, 1)
    board, message_id = await post_board(cog)
    view = await card(cog, who=member(8, "Dallas"), board=board)
    assert "Watched" not in labels(view)  # Dallas didn't add it
    assert "Remove" not in labels(view)
    await rate(view, "9", member(8, "Dallas"))
    text = layout_text(view)
    assert "You rated it **9/10**." in text and "Dallas (you)" in text
    [edit] = board_edits(channel, message_id)
    assert "⭐ 9.0 (1 rating)" in layout_text(edit["view"])
    await cog.repo.review(1, "tt0", 7, "Ripley", 5, None)
    await rate(view, "8", member(8, "Dallas"))  # changes theirs, reads others'
    text = layout_text(view)
    assert "⭐ 6.5 from 2 ratings" in text and "`5/10` Ripley" in text
    assert "Edit rating" in labels(view)
    assert not any(isinstance(c, discord.ui.Select) for c in view.walk_children())


async def test_whoever_added_it_marks_it_watched(cog, channel):
    await save(cog, 2)
    board, message_id = await post_board(cog)
    view = await card(cog, board=board)  # Ripley added it
    await press(view, "Watched", member())
    text = layout_text(view)
    assert "✅ Watched <t:" in text and "marked by Ripley" in text
    assert "Remove" not in labels(view)  # watched: a mod's call now
    assert "✅ Watched (1)" in layout_text(board_edits(channel, message_id)[-1]["view"])
    await press(view, "Not watched", member())
    assert "Back on the To watch list" in layout_text(view)
    assert (await cog.repo.get(1, "tt0")).watched_at is None


async def test_a_mod_marks_any_movie_and_removes_watched_ones(cog, channel):
    await save(cog, 1)
    view = await card(cog, who=member(9, "Ash", mod=True))
    await press(view, "Watched", member(9, "Ash", mod=True))
    assert "marked by Ash" in layout_text(view)
    assert "Remove" in labels(view)


async def test_a_stale_card_is_still_refused(cog, channel):
    await save(cog, 1)
    view = await card(cog, who=member(9, "Ash", mod=True))
    await press(view, "Watched", r := member(9, "Ash", mod=False))  # no longer a mod
    assert "Only Ripley (who added it) or a mod" in r.sent[0]["embed"].description


async def test_change_date_form(cog, channel):
    await save(cog, 1)
    view = await card(cog)
    await press(view, "Watched", member())
    await press(view, "Change date", m := member())
    [form] = m.modals
    fill(form, "day", "2026-13-01")
    await form.on_submit(bad := member())
    assert "like 2026-12-25" in bad.sent[0]["embed"].description
    fill(form, "day", "2026-12-01")
    await form.on_submit(member())
    saved = await cog.repo.get(1, "tt0")
    assert saved.watched_at == datetime(2026, 12, 1, 12, tzinfo=UTC)
    assert "Watched <t:" in layout_text(view)


def test_a_watched_day_cant_be_in_the_future():
    from butterbot.features.movies.views import watched_day

    today = datetime(2026, 12, 28, 3, tzinfo=UTC)
    assert watched_day(" 2026-12-28 ", today).hour == 12
    with pytest.raises(ValueError, match="hasn't happened"):
        watched_day("2026-12-29", today)


async def test_remove_asks_twice(cog, channel):
    await save(cog, 2)
    board, message_id = await post_board(cog)
    view = await card(cog, board=board)
    await cog.repo.review(1, "tt0", 8, "Dallas", 6, None)
    await press(view, "Remove", member())
    assert "and its 1 rating off the list for good" in layout_text(view)
    await press(view, "Press again to remove", member())
    assert "Removed **Movie 00**" in layout_text(view)
    assert [m.imdb_id for m in await cog.repo.for_guild(1)] == ["tt1"]
    assert "Movie 00" not in layout_text(board_edits(channel, message_id)[-1]["view"])


async def test_a_movie_removed_elsewhere_says_so(cog, channel):
    await save(cog, 2)
    board, _ = await post_board(cog)
    view = await card(cog)
    await cog.repo.remove(1, "tt0")
    await press(view, "Watched", member())
    assert "That movie was removed" in layout_text(view)
    await pick(board, "tt0", stale := member())  # the board's old menu
    assert stale.sent[0]["ephemeral"]
    assert "removed from the list" in stale.sent[0]["embed"].description


async def test_next_opens_your_own_copy_of_the_board(cog, channel):
    await save(cog, 12)
    await cog.repo.set_watched(1, "tt3", datetime(2026, 12, 1, tzinfo=UTC), 7, "R")
    board, board_id = await post_board(cog)
    await turn(board, board_id, "next:to_watch", i := member(8, "Dallas"))
    [reply] = i.sent
    view = reply["view"]
    assert reply["ephemeral"]
    text = layout_text(view)
    assert text.startswith("## 🎬 Nostromo's movies")  # the board, privately
    assert "🍿 To watch (11)" in text and "Page 2/3" in text
    assert "✅ Watched (1)" in text and "**[Movie 03]" in text
    assert {"Pick for tonight", "Add a movie"} <= set(labels(view))
    assert "Full list" not in labels(view)
    await press(view, "Next", member())
    text = layout_text(view)
    assert "`11.` **[Movie 11]" in text and "Page 3/3" in text
    assert "**[Movie 03]" in text  # Watched stays where it was
    await pick(view, "tt3", member())
    assert layout_text(view).startswith("## 🎬 Movie 03")
    await press(view, "Home", member())
    assert "Page 3/3" in layout_text(view)  # back where you were


async def test_pick_for_tonight_and_reroll(cog, channel):
    await save(cog, 3)
    await cog.repo.set_watched(1, "tt2", datetime(2026, 12, 1, tzinfo=UTC), 7, "R")
    board, _ = await post_board(cog)
    await press(board, "Pick for tonight", i := member())
    [reply] = i.sent
    pick_ = reply["view"]
    assert not reply.get("ephemeral")  # for the channel
    first = pick_.pick.imdb_id
    assert first in ("tt0", "tt1") and "## 🎲 Tonight:" in layout_text(pick_)
    await press(pick_, "Reroll", member())
    assert pick_.pick.imdb_id not in (first, "tt2")


async def test_pick_for_tonight_with_nothing_to_watch(cog, channel):
    board, _ = await post_board(cog)
    await press(board, "Pick for tonight", i := member())
    assert i.sent[0]["ephemeral"] and "Nothing left" in i.sent[0]["embed"].description


async def test_add_a_movie_from_the_board(cog, channel):
    board, message_id = await post_board(cog)
    await press(board, "Add a movie", i := member())
    [form] = i.modals
    fill(form, "title_input", "alien")
    await form.on_submit(f := member())
    [reply] = f.followups
    assert reply["ephemeral"]
    picker = reply["view"]
    await pick(picker, "tt1", member())
    await save_picked(picker, member(), note="  Watch   it in the dark ")
    saved = await cog.repo.get(1, "tt1")
    assert saved.added_note == "Watch it in the dark"  # spaces tidied
    assert saved.details.director == "Ridley Scott"  # details kept at add
    assert "**[Alien]" in layout_text(board_edits(channel, message_id)[-1]["view"])


async def test_an_old_movie_gets_its_details_once(cog, channel):
    await cog.repo.add(1, Movie("tt1", "Alien", *[None] * 8), 7, "Ripley")
    view = await card(cog, "tt1")
    assert "In space, no one can hear you scream." in layout_text(view)
    assert (await cog.repo.get(1, "tt1")).details.director == "Ridley Scott"


async def test_a_deleted_board_is_forgotten(cog, channel):
    await save(cog, 1)
    _, message_id = await post_board(cog)
    message = channel.get_partial_message(message_id)

    async def gone(**kwargs):
        raise http_error("Unknown Message", 404, discord.NotFound)

    message.edit = gone
    await cog.refresh(1)
    assert await cog.repo.boards(1) == []


async def test_a_new_click_replaces_the_old_private_panel(cog, channel):
    await save(cog, 7)
    board, board_id = await post_board(cog)
    await pick(board, "tt0", first := member(8, "Dallas"))
    await turn(board, board_id, "next:to_watch", second := member(8, "Dallas"))
    assert (await first.original_response()).deleted  # one private panel
    assert first.sent[0]["view"].is_finished()
    await turn(board, board_id, "next:to_watch", member(9, "Ash"))
    assert not (await second.original_response()).deleted  # someone else's stays


def test_old_boards_keep_working_after_a_restart(cog):
    from butterbot.features.movies.views import MovieBoard

    registered = MovieBoard(cog.actions)
    ids = {getattr(c, "custom_id", None) for c in registered.walk_children()}
    menus = {f"movie:open:{tab}" for tab in ("watching", "to_watch", "watched")}
    nexts = {f"movie:next:{tab}" for tab in ("watching", "to_watch", "watched")}
    assert {"movie:tonight", "movie:add", "movie:full"} | menus | nexts <= ids
    assert "movie:open" in ids  # boards from before each section had a menu
    assert registered.is_persistent()


async def test_the_save_form_note_shows_on_the_card_escaped(cog, channel):
    view = (await search(cog)).followups[0]["view"]
    await pick(view, "tt1", in_server())
    await press(view, "Save to server list", i := in_server())
    [form] = i.modals
    assert not form.note.required  # the note is optional
    await save_picked(view, in_server())
    assert (await cog.repo.get(1, "tt1")).added_note is None  # left empty
    await press(view, "Back to results", in_server())
    await pick(view, "tt2", in_server())
    await save_picked(view, in_server(), note="**best** @everyone")
    text = layout_text(await card(cog, "tt2"))
    assert "💬 “\\*\\*best\\*\\* @\u200beveryone”" in text


async def test_rate_and_comment_form_saves_both_and_prefills(cog, channel):
    await save(cog, 1)
    view = await card(cog, who=member(8, "Dallas"))
    await press(view, "Rate & comment", i := member(8, "Dallas"))
    [form] = i.modals
    assert form.comment.default is None
    choose(form, "score", "7")
    fill(form, "comment", "Slow start, great ending")
    await form.on_submit(member(8, "Dallas"))
    text = layout_text(view)
    assert "You rated it **7/10** with your comment." in text
    assert "Dallas (you)\n-# 💬 “Slow start, great ending”" in text
    assert "Edit rating" in labels(view)

    await press(view, "Edit rating", i := member(8, "Dallas"))
    [form] = i.modals
    assert form.comment.default == "Slow start, great ending"
    assert [o.value for o in form.score.options if o.default] == ["7"]
    choose(form, "score", "9")
    fill(form, "comment", "   ")  # emptied: the comment goes
    await form.on_submit(member(8, "Dallas"))
    [r] = await cog.repo.ratings(1, "tt0")
    assert (r.score, r.comment) == (9, None)
    assert "Edit rating" in labels(view)  # still rated


async def test_a_review_of_a_removed_movie_is_refused(cog, channel):
    await save(cog, 1)
    view = await card(cog, who=member(8, "Dallas"))
    await press(view, "Rate & comment", i := member(8, "Dallas"))
    [form] = i.modals
    await cog.repo.remove(1, "tt0")
    choose(form, "score", "5")
    await form.on_submit(member(8, "Dallas"))
    assert await cog.repo.ratings(1, "tt0") == []
    assert "That movie was removed." in layout_text(view)


async def test_long_comments_show_fewer_ratings_not_an_overfull_card(cog, channel):
    await save(cog, 1)
    for n in range(15):
        await cog.repo.review(
            1, "tt0", 100 + n, f"Fan {n:02}".ljust(32, "!"), 8, "*" * 120
        )  # fmt: skip (escaped, twice as long)
    view = await card(cog)
    text = layout_text(view)
    assert "-# and " in text and len(text) < 4000


async def test_the_save_form_saves_the_movie_it_was_opened_for(cog, channel):
    view = (await search(cog)).followups[0]["view"]
    await pick(view, "tt1", in_server())
    await press(view, "Save to server list", i := in_server())
    [form] = i.modals
    await press(view, "Back to results", in_server())
    await pick(view, "tt2", in_server())  # Aliens shown while the form is open
    fill(form, "note", "The first one")
    await form.on_submit(in_server())
    assert [m.title for m in await cog.repo.for_guild(1)] == ["Alien"]
    assert "Save to server list" in labels(view)  # Aliens isn't saved


async def test_the_adder_edits_their_note_others_cannot(cog, channel):
    await save(cog, 1)  # Ripley added it, with no note
    assert "Edit note" not in labels(await card(cog, who=member(8, "Dallas")))
    view = await card(cog)
    await press(view, "Add note", i := member())
    [form] = i.modals
    assert form.note.default is None
    fill(form, "note", "Watch it with the lights off")
    await form.on_submit(member())
    text = layout_text(view)
    assert "Note saved." in text and "💬 “Watch it with the lights off”" in text
    await press(view, "Edit note", i := member())
    [form] = i.modals
    assert form.note.default == "Watch it with the lights off"
    fill(form, "note", "")
    await form.on_submit(member())
    assert "Note removed." in layout_text(view)
    assert (await cog.repo.get(1, "tt0")).added_note is None


async def test_movie_list_goes_from_a_search_to_the_list(cog, channel):
    await save(cog, 2)
    view = (await search(cog)).followups[0]["view"]
    await press(view, "Home", i := member())
    [edit] = i.edits
    hub = edit["view"]
    assert view.is_finished() and hub is not view
    assert "Movie 00" in layout_text(hub) and "Movie 01" in layout_text(hub)
    await pick(hub, "tt1", member())  # cards open from it
    assert layout_text(hub).startswith("## 🎬 Movie 01")

    view = (await search(cog)).followups[0]["view"]
    await pick(view, "tt1", in_server())  # a search result's card has it too
    await press(view, "Home", i := member())
    assert "Movie 00" in layout_text(i.edits[0]["view"])


async def test_none_removes_your_rating_and_comment(cog, channel):
    await save(cog, 1)
    board, message_id = await post_board(cog)
    view = await card(cog, who=member(8, "Dallas"), board=board)
    await press(view, "Rate & comment", i := member(8, "Dallas"))
    [form] = i.modals
    assert "0" not in [o.value for o in form.score.options]  # nothing to remove
    await rate(view, "7", member(8, "Dallas"))
    await cog.repo.review(1, "tt0", 7, "Ripley", 5, "Fine")
    await press(view, "Edit rating", i := member(8, "Dallas"))
    [form] = i.modals
    choose(form, "score", "0")
    await form.on_submit(member(8, "Dallas"))
    text = layout_text(view)
    assert "Your rating was removed." in text and "Dallas" not in text
    assert "Rate & comment" in labels(view)
    [left] = await cog.repo.ratings(1, "tt0")
    assert left.user_name == "Ripley"  # only theirs went
    assert "⭐ 5.0 (1 rating)" in layout_text(
        board_edits(channel, message_id)[-1]["view"]
    )


# ---------------- Now watching ----------------


async def test_anyone_marks_now_watching_and_the_board_shows_it_first(cog, channel):
    await save(cog, 3)
    board, message_id = await post_board(cog)
    view = await card(cog, "tt1", who=member(9, "Dallas"), board=board)
    assert "Watched" not in labels(view)  # Dallas didn't add it...
    await press(view, "Now watching", member(9, "Dallas"))  # ...but can say it's on
    text = layout_text(view)
    assert "▶️ Now watching • started <t:" in text and "by Dallas" in text
    assert "Stop watching" in labels(view)
    drawn = layout_text(board_edits(channel, message_id)[-1]["view"])
    assert drawn.index("▶️ Now watching") < drawn.index("🍿 To watch (2)")
    assert "**[Movie 01]" in drawn.split("🍿 To watch")[0]  # on top, not twice
    assert "Movie 01" not in drawn.split("🍿 To watch")[1].split("\n-#")[0]

    await press(view, "Stop watching", member(9, "Dallas"))
    assert "back on To watch" in layout_text(view)
    assert not (await cog.repo.get(1, "tt1")).watching


async def test_watched_clears_now_watching(cog, channel):
    await save(cog, 1)
    view = await card(cog)
    await press(view, "Now watching", member())
    await press(view, "Watched", member())
    saved = await cog.repo.get(1, "tt0")
    assert saved.watched_at is not None and saved.watching_at is None
    assert "Now watching" not in labels(view) and "Stop watching" not in labels(view)
    assert not await cog.repo.set_watching(1, "tt0", datetime.now(UTC), "Ash")


async def test_tonight_never_picks_what_is_on_now(cog, channel):
    await save(cog, 2)
    await cog.repo.set_watching(1, "tt0", datetime.now(UTC), "Ash")
    board, _ = await post_board(cog)
    for _ in range(5):
        await press(board, "Pick for tonight", i := member())
        assert i.sent[0]["view"].pick.imdb_id == "tt1"


async def test_the_first_now_watching_stays(cog, channel):
    await save(cog, 1)
    ash = await card(cog, who=member(9, "Ash"))
    sam = await card(cog, who=member(8, "Sam"))  # both cards show Now watching
    await press(ash, "Now watching", member(9, "Ash"))
    await press(sam, "Now watching", r := member(8, "Sam"))
    assert r.sent[0]["ephemeral"] and "already on" in r.sent[0]["embed"].description
    assert (await cog.repo.get(1, "tt0")).watching_by_name == "Ash"


async def test_stop_watching_on_a_stale_card_says_so(cog, channel):
    await save(cog, 1)
    view = await card(cog)
    await press(view, "Now watching", member())
    stale = await card(cog, who=member(9, "Dallas"))
    await press(view, "Watched", member())  # the adder finished it meanwhile
    await press(stale, "Stop watching", r := member(9, "Dallas"))
    assert "isn't on right now" in r.sent[0]["embed"].description
    assert (await cog.repo.get(1, "tt0")).watched_at is not None


async def test_many_on_now_are_all_findable(cog, channel):
    await save(cog, 7)
    for k in range(7):
        await cog.repo.set_watching(1, f"tt{k}", datetime.now(UTC), "**Ash**")
    board, board_id = await post_board(cog)
    text = layout_text(board)
    assert "▶️ Now watching (7)" in text and "by \\*\\*Ash\\*\\*" in text
    assert "Movie 05" not in text
    await turn(board, board_id, "next:watching", i := member(8, "Dallas"))
    hub = i.sent[0]["view"]
    assert "Movie 06" in layout_text(hub)
    await pick(hub, "tt6", member())  # its own menu opens it
    assert layout_text(hub).startswith("## 🎬 Movie 06")
    await press(board, "Pick for tonight", t := member())
    assert "Everything left is on now" in t.sent[0]["embed"].description


async def test_a_full_board_of_long_titles_fits_discords_text_limit(cog, channel):
    """However many movies and however long their titles and names, the board
    and every page of someone's copy stay under 4000 characters: titles are
    cut."""
    name = "*" * 32  # Discord's longest display name, doubled by escaping
    for k in range(40):
        film = Movie(
            f"tt{k:08}", "*" * 250, "2000", None, None, None, None, None, None, None
        )
        await cog.repo.add(1, film, 7, name)
        await cog.repo.review(1, f"tt{k:08}", 7, name, 10, None)
    for k in range(8):
        await cog.repo.set_watching(1, f"tt{k:08}", datetime.now(UTC), name)
    for k in range(8, 20):
        await cog.repo.set_watched(1, f"tt{k:08}", datetime.now(UTC), 7, name)
    board, board_id = await post_board(cog)  # a board over the limit raises here
    assert "\\*" * 49 + "…](" in layout_text(board)  # cut, then escaped
    await turn(board, board_id, "next:to_watch", i := member(8, "Dallas"))
    hub = i.sent[0]["view"]
    for _ in range(3):  # every section past page 1
        nexts = [c for c in hub.walk_children() if getattr(c, "label", "") == "Next"]
        for button in nexts:
            if not button.disabled:
                await button.callback(member())
        assert hub.content_length() <= 4000


def section_button(board, custom_id):
    return next(
        c for c in board.walk_children() if getattr(c, "custom_id", "") == custom_id
    )


async def turn(board, board_id, way_tab, who):
    """Press Previous or Next ("next:to_watch") under a section of the
    posted board `board_id`."""
    who.message = FakeMessage(board_id)
    await section_button(board, f"movie:{way_tab}").callback(who)


async def test_next_under_a_board_section_opens_its_page_2_privately(cog, channel):
    await save(cog, 13)
    for k in range(7, 13):
        when = datetime(2026, 12, k, tzinfo=UTC)
        await cog.repo.set_watched(1, f"tt{k}", when, 7, "R")
    board, board_id = await post_board(cog)
    text = layout_text(board)
    assert "🍿 To watch (7)" in text and "✅ Watched (6)" in text
    backs = [c for c in board.walk_children() if getattr(c, "label", "") == "Previous"]
    assert len(backs) == 2 and all(b.disabled for b in backs)  # on page 1
    await turn(board, board_id, "next:to_watch", i := member(8, "Dallas"))
    [reply] = i.sent
    hub = reply["view"]
    text = layout_text(hub)
    assert reply["ephemeral"] and "`6.` **[Movie 05]" in text and "Page 2/2" in text
    assert "**[Movie 12]" in text  # other sections on page 1
    await turn(board, board_id, "next:watched", w := member(8, "Dallas"))
    text = layout_text(w.sent[0]["view"])
    assert "**[Movie 07]" in text and "**[Movie 12]" not in text  # oldest last
    assert "**[Movie 07]" not in layout_text(board)  # the board stays on page 1


async def test_a_short_board_has_no_pages_but_old_posts_hear_next(cog, channel):
    await save(cog, 5)
    board, _ = await post_board(cog)
    assert "Next" not in labels(board)
    registered = MovieBoard(cog.actions)  # what cog_load adds for old posts
    for tab in ("watching", "to_watch", "watched"):
        assert section_button(registered, f"movie:next:{tab}")


async def test_titles_are_escaped_in_board_and_list_lines(cog, channel):
    film = Movie("tt9", "*batteries [not] included", "1987", *[None] * 7)
    await cog.repo.add(1, film, 7, "Ripley")
    board, _ = await post_board(cog)
    assert "**[\\*batteries \\[not\\] included](" in layout_text(board)


async def test_startup_redraws_every_posted_board(cog, channel):
    await save(cog, 1)
    _, message_id = await post_board(cog)
    await cog._redraw_boards()
    [edit] = board_edits(channel, message_id)
    assert "Movie 00" in layout_text(edit["view"])


async def test_the_poster_turns_their_own_board_and_it_keeps_its_pages(cog, channel):
    await save(cog, 12)
    board, board_id = await post_board(cog)  # posted by Ripley (7)
    await turn(board, board_id, "next:to_watch", owner := member(mod=True))
    assert owner.sent == []  # no private copy: the board itself turned
    [edit] = owner.edits
    turned = edit["view"]
    assert "Page 2/3" in layout_text(turned)
    assert not section_button(turned, "movie:prev:to_watch").disabled
    assert board_edits(channel, board_id) == []  # no other board redrawn
    await cog.repo.review(1, "tt0", 8, "Dallas", 9, None)
    await cog.refresh(1)  # a change redraws it on the same page
    assert "Page 2/3" in layout_text(board_edits(channel, board_id)[-1]["view"])
    await turn(turned, board_id, "prev:to_watch", back := member(mod=True))
    assert "Page 1/3" in layout_text(back.edits[0]["view"])


async def test_previous_after_the_list_shrinks_goes_back_a_page(cog, channel):
    await save(cog, 12)
    _, board_id = await post_board(cog)
    pages = {"watching": 0, "to_watch": 2, "watched": 0}
    await cog.repo.set_pages(board_id, pages)
    board = cog._board(1, await cog.repo.for_guild(1), pages)  # as posted
    for k in range(6):  # To watch down to 6: 2 pages, page 3 is gone
        await cog.repo.remove(1, f"tt{k}")
    await turn(board, board_id, "prev:to_watch", owner := member(mod=True))
    assert "Page 1/2" in layout_text(owner.edits[0]["view"])


async def test_home_from_a_card_goes_back_to_the_boards_pages(cog, channel):
    await save(cog, 12)
    _, board_id = await post_board(cog)
    pages = {"watching": 0, "to_watch": 1, "watched": 0}
    await cog.repo.set_pages(board_id, pages)
    board = cog._board(1, await cog.repo.for_guild(1), pages)  # as posted
    i = member(8, "Dallas")
    i.message = FakeMessage(board_id)
    await pick(board, "tt5", i)  # a movie on the board's page 2
    view = i.sent[0]["view"]
    await press(view, "Home", member(8, "Dallas"))
    assert "Page 2/3" in layout_text(view)


async def test_a_full_server_refuses_new_boards_but_yours_moves(cog, channel):
    from butterbot.features.movies.cog import BOARDS_PER_SERVER

    for user in range(100, 100 + BOARDS_PER_SERVER):
        await post_board(cog, member(user, "Someone"))
    await cog.board.callback(cog, late := member(999, "Late"))
    assert late.sent[0]["ephemeral"] and "has 10 movie boards" in (
        late.sent[0]["embed"].description
    )
    _, moved = await post_board(cog, member(100, "Someone"))  # theirs moves
    assert moved in [b.message_id for b in await cog.repo.boards(1)]


async def test_everyone_posts_their_own_board_of_the_same_list(cog, channel):
    await save(cog, 7)
    _, ripley = await post_board(cog)
    _, dallas = await post_board(cog, member(8, "Dallas"))  # anyone, not a mod
    assert not channel.get_partial_message(ripley).deleted  # both stay
    await cog.repo.review(1, "tt0", 9, "Ash", 9, None)
    await cog.refresh(1)
    for board_id in (ripley, dallas):  # both show the new rating
        assert "⭐ 9.0" in layout_text(board_edits(channel, board_id)[-1]["view"])
    _, again = await post_board(cog, member(8, "Dallas"))
    assert channel.get_partial_message(dallas).deleted  # one board a person
    ids = [b.message_id for b in await cog.repo.boards(1)]
    assert ids == [ripley, again]


async def test_the_board_from_before_goes_when_someone_posts(cog, channel, db):
    async with db.transaction():
        await db.connection.execute(
            "INSERT INTO guild_settings (guild_id, movie_board_channel_id, "
            "movie_board_message_id) VALUES (1, 55, 4242)"
        )
    await cog.repo.adopt_old_board()
    [old] = await cog.repo.boards(1)
    assert (old.message_id, old.owner_id) == (4242, 0)  # nobody turns it
    await cog.repo.adopt_old_board()  # twice is fine
    _, theirs = await post_board(cog, member(8, "Dallas"))  # not a mod: it stays
    assert not channel.get_partial_message(4242).deleted
    await cog.repo.drop_board(theirs)
    _, mine = await post_board(cog)  # a mod's replaces it
    assert channel.get_partial_message(4242).deleted
    assert [b.message_id for b in await cog.repo.boards(1)] == [mine]
