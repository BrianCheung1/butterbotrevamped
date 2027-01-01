"""/valorant stats, mmr and leaderboard, the remove commands and the background
loading, run through the cog with a fake service."""

import dataclasses

import discord
import pytest

from butterbot.core import lasting
from butterbot.core.embeds import Color
from butterbot.features.valorant import cog as cog_module
from butterbot.features.valorant import rules, views
from butterbot.features.valorant.api import (
    ApiUnavailable,
    PlayerNotFound,
    RateLimited,
    ValorantNotConfigured,
)
from butterbot.features.valorant.cog import Valorant, error_text, error_title
from butterbot.features.valorant.service import NoMatches
from butterbot.features.valorant.views import StatsScreen
from tests.fakes import (
    FakeBot,
    FakeInteraction,
    FakeMessage,
    FakeUser,
    items,
    layout_text,
    pick,
    pick_many,
    press,
    redrawn,
)
from tests.valorant.test_rules import NOW
from tests.valorant.test_screens import mmr_report, stats_report

BOARD = [
    {"name": "BoB", "tag": "NA1", "rank": "Gold 3", "elo": 40,
     "last_updated": "2026-01-10 12:00:00"},
    {"name": "amy", "tag": "EU2", "rank": "Gold 1", "elo": 10,
     "last_updated": "2026-01-10 12:00:00"},
]  # fmt: skip


class Service:
    """Answers with `stats`/`mmr` (a report, a list of reports in turn, or an
    exception), the leaderboard BOARD, and removes whoever is on it."""

    def __init__(self, stats=None, mmr=None) -> None:
        from butterbot.core.cooldown import Cooldown

        self._stats, self._mmr = stats, mmr
        self.asked: list[tuple] = []
        self.refreshes = Cooldown(120, clock=lambda: self.clock)
        self.clock = 1000.0

    async def stats(self, name, tag, region, period, background=False, fresh=False):
        self.asked.append((name, tag, region, period) + (("fresh",) if fresh else ()))
        answer = self._stats.pop(0) if isinstance(self._stats, list) else self._stats
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def saved_game(self, match_id):
        return None

    async def renamed(self, puuid):
        return None  # a test that renames sets its own

    async def mmr(self, name, tag, region, period, fresh=False):
        self.asked.append(("mmr", name, tag, period, fresh))
        if isinstance(self._mmr, Exception):
            raise self._mmr
        return self._mmr

    async def leaderboard(self):
        return rules.sort_leaderboard([dict(p) for p in BOARD])

    async def pi_board(self):
        self.pi_reads = getattr(self, "pi_reads", 0) + 1
        from butterbot.features.valorant.service import PiBoard

        return PiBoard([{**BOARD[1], "count": 3}, {**BOARD[0], "count": 1}], 40, 52)

    async def remove(self, players):
        known = {(e["name"].lower(), e["tag"].lower()) for e in BOARD}
        return [p for p in players if p in known]


@pytest.fixture
def cog(db):
    return Valorant(FakeBot(db))


async def saved_report(n=20):
    return dataclasses.replace(await stats_report(n), source="saved")


async def click(screen, label):
    """Press a button on a lasting screen: the screen it drew."""
    await press(screen, label, pressed := FakeInteraction())
    return redrawn(pressed)


def board_option(screen, key: str):
    """The leaderboard's board menu option for this board."""
    menu = next(c.item for c in screen.walk_children() if isinstance(c, lasting.Choose))
    return next(o for o in menu.options if o.value.split(".")[0] == key)


async def show_board(screen, key: str, pressed=None):
    """Pick a board in the leaderboard's menu: the screen it drew."""
    pressed = pressed or FakeInteraction()
    await pick(screen, board_option(screen, key).value, pressed)
    return redrawn(pressed)


# ---------------- Errors ----------------


@pytest.mark.parametrize(
    "error, text, title",
    [
        (ValorantNotConfigured(), "isn't set up", "Valorant unavailable"),
        (PlayerNotFound(), "**bob#na1** wasn't found", "Player not found"),
        (RateLimited(42), "Try again in 42 seconds", "Slow down"),
        (ApiUnavailable(), "isn't responding", "Valorant unavailable"),
        (NoMatches("No ranked games today."), "No ranked games", "No matches in"),
    ],
)
def test_error_messages(error, text, title):
    assert text in error_text(error, "bob", "na1")
    assert error_title(error).startswith(title)


def test_an_unnamed_player_is_that_player():
    assert error_text(PlayerNotFound()).startswith("That player")


# ---------------- /valorant stats ----------------


async def test_stats_shows_loading_then_the_report(cog):
    report = await saved_report()
    cog.service = Service(report)
    i = FakeInteraction()
    await cog.stats.callback(cog, i, " @BoB ", " #NA1", None, " NA ")
    assert cog.service.asked == [("BoB", "NA1", "na", "act")]
    assert "BoB" in i.sent[0]["embed"].title  # the loading screen, at once
    [shown] = (await i.original_response()).edits
    assert isinstance(shown["view"], StatsScreen) and not shown["view"].loading
    assert shown["embed"] is None  # the loading embed made way for the screen
    assert "## 📊 BoB#NA1\n-# Overview" in layout_text(shown["view"])
    assert cog._loading == set()  # saved matches: nothing more to load


async def test_stats_errors_are_private(cog):
    cog.service = Service(PlayerNotFound())
    i = FakeInteraction()
    await cog.stats.callback(cog, i, "bob", "na1", None, None)
    [refusal] = i.followups
    assert refusal["ephemeral"] and refusal["embed"].title.endswith("Player not found")


async def test_loading_keeps_editing_until_complete(cog):
    start = dataclasses.replace(await stats_report(5), expected=20, source="live")
    more = dataclasses.replace(await stats_report(10), expected=20, source="live")
    done = dataclasses.replace(more, source="saved")
    cog.service = Service([more, done])
    view = StatsScreen(start, owner_id=1, loading=True)
    view.message = FakeMessage()
    await cog._finish_loading(view, "bob", "na1", "na", "act", seconds=5)
    assert len(view.message.edits) == 2 and not view.loading


async def test_loading_that_makes_no_progress_stops(cog):
    partial = dataclasses.replace(await stats_report(5), expected=20, source="live")
    cog.service = Service([partial, partial])
    view = StatsScreen(partial, owner_id=1, loading=True)
    view.message = FakeMessage()
    await cog._finish_loading(view, "bob", "na1", "na", "act", seconds=5)
    assert len(view.message.edits) == 1 and not view.loading


async def test_loading_stops_when_the_api_fails(cog):
    partial = dataclasses.replace(await stats_report(5), expected=20, source="live")
    cog.service = Service([RateLimited(30)])
    view = StatsScreen(partial, owner_id=1, loading=True)
    view.message = FakeMessage()
    await cog._finish_loading(view, "bob", "na1", "na", "act", seconds=5)
    assert (
        len(view.message.edits) == 1 and not view.loading
    )  # the API failed: show what loaded


async def test_stats_refresh_reads_again_once_per_cooldown(cog):
    report = await saved_report()
    cog.service = Service([report, await saved_report(5)])
    await cog.stats.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    screen = (await i.original_response()).edits[-1]["view"]
    await press(screen, "Refresh", r := FakeInteraction())
    assert cog.service.asked[-1][-1] == "fresh"  # the rank skips the cache
    assert r.deferred and r.original_edits[0]["view"] is screen
    assert "**5 Competitive matches**" in layout_text(screen)
    # Later edits (loading, timeout) go through the click's newer token.
    assert screen.message is await r.original_response()
    await press(screen, "Refresh", early := FakeInteraction())
    assert "Refresh again in 2m 0s" in early.sent[0]["embed"].description


async def test_a_refresh_that_finds_new_games_loads_them_like_the_command(cog):
    report = await saved_report()
    more = dataclasses.replace(await stats_report(25), expected=30, source="live")
    cog.service = Service([report, more])
    await cog.stats.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    screen = (await i.original_response()).edits[-1]["view"]
    cog._track = lambda coro: coro.close()  # the background part: tested above
    await press(screen, "Refresh", r := FakeInteraction())
    assert screen.loading and "Loading" in layout_text(screen)
    [entry] = await cog.loading.all()
    assert entry.token == r.token  # resumable through the click's token
    refresh = next(c for c in items(screen) if getattr(c, "label", "") == "Tracker.gg")
    assert refresh.url  # while loading: just the link, no Refresh


async def test_a_failed_stats_refresh_can_be_tried_again_at_once(cog):
    report = await saved_report()
    cog.service = Service([report, PlayerNotFound(), report])
    await cog.stats.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    screen = (await i.original_response()).edits[-1]["view"]
    await press(screen, "Refresh", failed := FakeInteraction())
    assert failed.followups[0]["ephemeral"]
    await press(screen, "Refresh", again := FakeInteraction())
    assert again.original_edits  # not "looked up moments ago"


def test_a_full_scoreboard_fits_on_one_message():
    from butterbot.features.valorant import rules

    long = "x" * 400  # names, agents and ranks far longer than real ones
    players = [
        {"puuid": f"p{n}", "name": long, "tag": "1", "team": team,
         "character": long, "currenttier_patched": long, "stats": {}}
        for n, team in enumerate(["Red"] * 5 + ["Blue"] * 5)
    ]  # fmt: skip
    details = {"data": {"metadata": {"map": "Ascent", "mode": "Competitive"},
                        "players": {"all_players": players},
                        "teams": {"red": {"rounds_won": 13},
                                  "blue": {"rounds_won": 11}}}}  # fmt: skip
    cards = views.scoreboard_cards(details, "p0", rules.match_detail(details), long * 9)
    assert sum(c.content_length() for c in cards) <= 4000


@pytest.mark.parametrize(
    "puuid, header, color",
    [
        (
            "p7",
            "## Defeat 11-13\nAscent • Competitive • you were 🔵 Blue",
            Color.FAILURE,
        ),
        (
            "p0",
            "## Victory 13-11\nAscent • Competitive • you were 🔴 Red",
            Color.SUCCESS,
        ),
        (None, "## Red Victory 13-11\nAscent • Competitive", views.GREY),  # not in it
    ],
)
def test_the_scoreboard_says_how_the_game_went_for_you(puuid, header, color):
    from butterbot.features.valorant import rules

    players = [
        {"puuid": f"p{n}", "name": "a", "tag": "1", "team": team, "stats": {}}
        for n, team in enumerate(["Red"] * 5 + ["Blue"] * 5)
    ]
    details = {"data": {"metadata": {"map": "Ascent", "mode": "Competitive"},
                        "players": {"all_players": players},
                        "teams": {"red": {"rounds_won": 13},
                                  "blue": {"rounds_won": 11}}}}  # fmt: skip
    cards = views.scoreboard_cards(details, puuid, rules.match_detail(details))
    assert header in layout_text(cards[0])
    assert cards[0].accent_colour == color  # green won, red lost, grey not in it


async def test_stats_and_mmr_screens_last_until_the_bot_stops(cog):
    cog.service = Service(await saved_report(), mmr=mmr_report([20]))
    await cog.stats.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    stats = (await i.original_response()).edits[-1]["view"]
    await cog.mmr.callback(cog, m := FakeInteraction(), "bob", "na1", None, None)
    mmr = m.followups[0]["view"]
    assert stats.timeout is None and mmr.timeout is None  # no 5-minute timer
    from butterbot.core.views import PANELS

    await PANELS.close_all()  # what main.py does when the bot stops
    assert stats.is_finished() and mmr.is_finished()  # greyed for the restart


# ---------------- /valorant mmr ----------------


async def test_mmr_is_one_card_with_its_chart(cog):
    cog.service = Service(mmr=mmr_report([20, -10, 15]))
    await cog.mmr.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    [reply] = i.followups
    screen = reply["view"]
    assert "embed" not in reply and reply["file"].filename == "rr.png"
    assert "## 🎯 BoB#NA1" in layout_text(screen)
    gallery = [x for x in items(screen) if isinstance(x, discord.ui.MediaGallery)]
    assert gallery[0].items[0].media.url == "attachment://rr.png"  # shown once


async def test_someone_elses_period_pick_opens_their_own_mmr_screen(cog):
    from butterbot.core.views import COPY_TIMEOUT

    cog.service = Service(mmr=mmr_report([20, -10, 15]))
    await cog.mmr.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    screen = i.followups[0]["view"]
    [menu] = [c for c in items(screen) if isinstance(c, discord.ui.Select)]
    assert screen.period != "month"
    other = FakeInteraction(FakeUser(2), values=["month"])
    other.data["custom_id"] = menu.custom_id
    assert not await screen.interaction_check(other)  # the owner's isn't changed
    [copy] = other.followups
    mine = copy["view"]
    assert copy["ephemeral"] and ("file" in copy) == mine.chart_shown
    assert (mine.owner_id, mine.period, mine.timeout) == (2, "month", COPY_TIMEOUT)
    assert screen.period != "month" and not other.edits


async def test_mmr_without_matches_has_no_chart(cog):
    report = mmr_report([])
    report.summary = None
    cog.service = Service(mmr=report)
    await cog.mmr.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    [reply] = i.followups
    assert "file" not in reply and "No ranked matches" in layout_text(reply["view"])


async def test_mmr_period_menu_reuses_the_loaded_history(cog, monkeypatch):
    monkeypatch.setattr(views, "utcnow", lambda: NOW)  # the test history's "now"
    cog.service = Service(mmr=mmr_report([20, -10, 15], period="session"))
    await cog.mmr.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    screen = i.followups[0]["view"]
    asked = len(cog.service.asked)
    await pick(screen, "week", p := FakeInteraction())
    assert len(cog.service.asked) == asked  # no new lookup
    assert "Last 7 days" in layout_text(screen) and "+25 RR" in layout_text(screen)
    assert p.original_edits[0]["attachments"][0].filename == "rr.png"


async def test_mmr_tracker_link_is_a_button_beside_refresh(cog):
    cog.service = Service(mmr=mmr_report([20, -10, 15]))
    await cog.mmr.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    screen = i.followups[0]["view"]
    link = next(c for c in items(screen) if getattr(c, "label", "") == "Tracker.gg")
    assert link.url and "tracker.gg" in link.url and not link.disabled
    assert "](" not in layout_text(screen)  # no link left in the text


async def test_mmr_refresh_looks_up_again_once_per_cooldown(cog):
    cog.service = Service(mmr=mmr_report([20, -10, 15]))
    await cog.mmr.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    screen = i.followups[0]["view"]
    assert "press Refresh for the latest" in layout_text(screen)  # may be cached
    await press(screen, "Refresh", r := FakeInteraction())
    assert cog.service.asked[-1][-1] is True  # fresh: skips the cache
    assert r.deferred and r.original_edits[0]["view"] is screen
    assert "Updated <t:" in layout_text(screen)
    await press(screen, "Refresh", early := FakeInteraction())
    assert "Refresh again in 2m 0s" in early.sent[0]["embed"].description
    cog.service.clock += 121  # two minutes later, for anyone
    await press(screen, "Refresh", FakeInteraction())
    assert len([a for a in cog.service.asked if a[-1] is True]) == 2


async def test_a_failed_refresh_can_be_tried_again_at_once(cog):
    cog.service = Service(mmr=mmr_report([20]))
    await cog.mmr.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    screen = i.followups[0]["view"]
    cog.service._mmr = PlayerNotFound()
    await press(screen, "Refresh", failed := FakeInteraction())
    assert failed.followups[0]["ephemeral"]
    cog.service._mmr = mmr_report([20])
    await press(screen, "Refresh", again := FakeInteraction())
    assert again.original_edits  # not "looked up moments ago"


@pytest.mark.parametrize(
    "error, title", [(PlayerNotFound(), "Player not found"), (ValueError(), "rank")]
)
async def test_mmr_errors_are_private(cog, error, title):
    cog.service = Service(mmr=error)
    await cog.mmr.callback(cog, i := FakeInteraction(), "bob", "na1", None, None)
    [refusal] = i.followups
    assert refusal["ephemeral"] and title in refusal["embed"].title


# ---------------- /valorant leaderboard and removing players ----------------


async def test_the_leaderboard(cog):
    cog.service = Service()
    await cog.leaderboard.callback(cog, i := FakeInteraction(), None, None)
    assert "BoB" in layout_text(i.followups[0]["view"])


async def test_the_leaderboards_games_pied_tab(cog):
    cog.service = Service()
    lasting.register(cog.bot, views.LIST_KEY, cog._list_page)
    await cog.leaderboard.callback(cog, i := FakeInteraction(), None, None)
    screen = i.followups[0]["view"]
    screen = await show_board(screen, "pi", pressed := FakeInteraction())
    text = layout_text(screen)
    assert "`1     3      -` amy#EU2\n❔ `2     1      -` BoB#NA1" in text
    assert "2 players • 40/52 games read" in text
    assert pressed.response.is_done()  # deferred while it reads the saved games
    screen = await show_board(screen, "ranks")
    assert cog.service.pi_reads == 1  # the Ranks board doesn't need saved games


async def test_finding_one_player_on_the_leaderboard(cog):
    cog.service = Service()
    await cog.leaderboard.callback(cog, i := FakeInteraction(), "@AMY ", "#eu2")
    text = layout_text(i.followups[0]["view"])
    assert "**#2** of 2 players\n**Gold 1** • 10 RR" in text
    assert "Games pied • **3** all time" in text


@pytest.mark.parametrize(
    "name, tag, text",
    [("zed", "na1", "isn't on the leaderboard"), ("bob", None, "Give both")],
)
async def test_leaderboard_lookups_that_fail(cog, name, tag, text):
    cog.service = Service()
    i = FakeInteraction()
    await cog.leaderboard.callback(cog, i, name, tag)
    [refusal] = i.sent or i.followups
    assert refusal["ephemeral"] and text in refusal["embed"].description


async def test_removing_players_from_a_checklist(cog):
    cog.service = Service()
    await cog.remove.callback(cog, i := FakeInteraction())
    [reply] = i.sent
    panel = reply["view"]
    assert reply["ephemeral"]
    assert "Tick who to remove" in layout_text(panel)
    await pick_many(panel, ["bob#na1", "amy#eu2"], FakeInteraction())
    await press(panel, "Remove 2 players", click := FakeInteraction())
    text = layout_text(panel)
    assert "✅ Removed **2 players**: amy#EU2, BoB#NA1" in text
    assert "Nobody left to remove." in text and click.edits


# ---------------- Autocomplete and the loops ----------------


async def test_autocomplete_never_raises(cog, monkeypatch):
    async def broken(*args):
        raise RuntimeError("database gone")

    monkeypatch.setattr(cog.repo, "search_names", broken)
    monkeypatch.setattr(cog.repo, "search_tags", broken)
    i = FakeInteraction()
    assert await cog.name_autocomplete(i, "b") == []
    i.namespace = type("Namespace", (), {"name": None})()
    assert await cog.tag_autocomplete(i, "n") == []
    i.namespace.name = "bob"
    assert await cog.tag_autocomplete(i, "n") == []


async def test_the_daily_leaderboard_is_broadcast(cog, monkeypatch):
    cog.service = Service()
    sent = []

    async def broadcast(bot, key, post, view=None, event=None):
        assert event == "valorant"  # a server can turn this board off
        sent.append((key, post))

    monkeypatch.setattr(cog.bot.channels, "broadcast", broadcast)
    await cog.daily_leaderboard.coro(cog)
    [(key, post)] = sent
    assert key == cog_module.LEADERBOARD_CHANNEL and post.timeout is None
    assert "Valorant Leaderboard" in layout_text(post)


async def test_the_daily_posts_pages_are_drawn_from_the_board_now(cog):
    cog.service = Service()
    await cog.cog_load()  # registers the post's lasting buttons
    assert cog.bot.dynamic_items
    post = await cog._board_page(None, "", 7)  # past the end: the last page
    assert "Valorant Leaderboard" in layout_text(post)
    assert "Ranks " in layout_text(post) and post.timeout is None


async def test_autocomplete_ignores_a_typed_at_and_hash(cog):
    await cog.repo.save("bob", "na1", "Gold 3", 40)
    i = FakeInteraction()
    names = await cog.name_autocomplete(i, "@bo")
    assert [c.value for c in names] == ["bob"]
    i.namespace = type("Namespace", (), {"name": "@bob"})()
    assert [c.value for c in await cog.tag_autocomplete(i, "#n")] == ["na1"]


async def test_games_pied_switches_between_this_act_and_all_time(cog):
    from butterbot.features.valorant.service import PiBoard

    cog.service = Service()
    everyone = [
        {**BOARD[1], "count": 3, "place": 1},
        {**BOARD[0], "count": 1, "place": 2},
    ]

    async def pi_board():
        return PiBoard(
            everyone, 40, 52, "e11a6", [{**BOARD[0], "count": 1, "place": 1}], 9,
            "2026-10-14T02:12:49.831Z",
        )  # fmt: skip

    cog.service.pi_board = pi_board
    lasting.register(cog.bot, views.LIST_KEY, cog._list_page)
    await cog.leaderboard.callback(cog, i := FakeInteraction(), None, None)
    screen = i.followups[0]["view"]
    screen = await show_board(screen, "pi")
    text = layout_text(screen)  # opens on this act
    assert "`1     1      -` BoB#NA1" in text and "amy" not in text
    assert "1 player • V26 Act 6 • 9 games read" in text
    screen = await click(screen, "All time")
    text = layout_text(screen)
    assert "`1     3      -` amy#EU2" in text
    assert "40/52 games read" in text
    assert "Counting from <t:1791943969:D>. A game counts once" in text
    screen = await click(screen, "This act")
    text = layout_text(screen)
    assert "amy" not in text and "Counting from" not in text


async def test_4_20s_and_goose_eggs_have_their_own_tabs(cog):
    from butterbot.features.valorant.service import PiBoard

    cog.service = Service()
    blazed = [{**BOARD[1], "count": 2, "exact": 1, "place": 1}]
    eggs = [{**BOARD[0], "count": 1, "exact": 0, "place": 1}]

    async def pi_board():
        return PiBoard([], 40, 40, others={"blaze": (blazed, []), "zero": (eggs, eggs)})

    cog.service.pi_board = pi_board
    lasting.register(cog.bot, views.LIST_KEY, cog._list_page)
    await cog.leaderboard.callback(cog, i := FakeInteraction(), None, None)
    screen = i.followups[0]["view"]
    menu = next(c.item for c in screen.walk_children() if isinstance(c, lasting.Choose))
    assert [o.label for o in menu.options] == [
        # emojis aren't loaded in tests, so each score line's stand-in leads its label
        "Ranks", *(f"{line.fallback} {line.label}" for line in views.SCORE_LINES),
        "Most first bloods",
        "Most first deaths", "Most often match MVP", "Most often bottom frag",
        "Most often last in the lobby", "Highest headshot %", "Lowest headshot %",
        "Highest body shot %", "Lowest body shot %",
    ]  # fmt: skip
    assert [o.label for o in menu.options if o.default] == ["Ranks"]
    buttons = [c for c in screen.walk_children() if isinstance(c, lasting.Press)]
    assert buttons == []  # one board on the first page: nothing else to press
    screen = await show_board(screen, "blaze")
    text = layout_text(screen)
    assert "Most 4/20s" in text and "Exact" in text and "amy#EU2" in text
    assert "4/20: your score hit 4 kills, 20 deaths" in text
    screen = await show_board(screen, "zero")
    text = layout_text(screen)
    assert "Most goose eggs" in text and "BoB#NA1" in text
    assert "Exact" not in text  # a 0-kill game can only end on it
    assert "ended the game with 0 kills and 10+ deaths" in text


async def test_the_openers_tab_ranks_first_bloods_and_deaths_by_share(cog):
    from butterbot.features.valorant.service import PiBoard

    cog.service = Service()
    fb = [{**BOARD[1], "count": 412, "rounds": 2950, "rate": 412 / 2950, "place": 1}]
    fd = [{**BOARD[0], "count": 300, "rounds": 1000, "rate": 0.3, "place": 1}]

    async def pi_board():
        return PiBoard([], 40, 40, others={"fb": (fb, []), "fd": (fd, fd)})

    cog.service.pi_board = pi_board
    lasting.register(cog.bot, views.LIST_KEY, cog._list_page)
    await cog.leaderboard.callback(cog, i := FakeInteraction(), None, None)
    screen = i.followups[0]["view"]
    screen = await show_board(screen, "fb")
    text = layout_text(screen)
    assert "Most first bloods" in text and "412/2,950" in text and "14.0%" in text
    assert "amy#EU2" in text and "% of rounds, so more games" in text
    screen = await show_board(screen, "fd")
    text = layout_text(screen)
    assert "Most first deaths" in text and "300/1,000" in text and "30.0%" in text
    assert "BoB#NA1" in text


async def test_the_mvps_tab_ranks_mvps_and_bottom_frags_by_share_of_games(cog):
    from butterbot.features.valorant.service import PiBoard

    cog.service = Service()
    mvp = [{**BOARD[1], "count": 30, "games": 120, "rate": 0.25, "place": 1}]
    bottom = [{**BOARD[0], "count": 40, "games": 100, "rate": 0.4, "place": 1}]
    last = [{**BOARD[0], "count": 15, "games": 100, "rate": 0.15, "place": 1}]

    async def pi_board():
        return PiBoard([], 40, 40, others={"mvp": (mvp, []), "bottom": (bottom, []),
                                          "last": (last, [])})  # fmt: skip

    cog.service.pi_board = pi_board
    lasting.register(cog.bot, views.LIST_KEY, cog._list_page)
    await cog.leaderboard.callback(cog, i := FakeInteraction(), None, None)
    screen = await show_board(i.followups[0]["view"], "mvp")
    text = layout_text(screen)
    assert "Most often match MVP" in text and "30/120" in text and "25.0%" in text
    assert "amy#EU2" in text and "% of games, so more games" in text
    screen = await show_board(screen, "bottom")
    text = layout_text(screen)
    assert "Most often bottom frag" in text and "40/100" in text
    assert "lowest combat score on their team" in text
    screen = await show_board(screen, "last")
    assert "Most often last in the lobby" in layout_text(screen)
    # Buttons from before the menu ("tab.span.board.page") still open their board
    assert views.BoardState.read("mvp.a.bottom.0") == views.BoardState("bottom")
    assert views.BoardState.read("openers.t.fd.2") == views.BoardState("fd", True, 2)
    assert views.BoardState.read("blaze.t.fb.1") == views.BoardState("blaze", True, 1)
    assert views.BoardState.read("nope.a.0") == views.BoardState()


async def test_shot_boards_rank_headshots_and_body_shots_both_ways(cog):
    from butterbot.features.valorant.service import PiBoard

    cog.service = Service()
    high = [{**BOARD[1], "count": 300, "shots": 1000, "rate": 0.3, "place": 1},
            {**BOARD[0], "count": 100, "shots": 1000, "rate": 0.1, "place": 2}]  # fmt: skip

    async def pi_board():
        return PiBoard(
            [], 40, 40, others={"hs": (high, []), "hs_low": (high[::-1], [])}
        )

    cog.service.pi_board = pi_board
    lasting.register(cog.bot, views.LIST_KEY, cog._list_page)
    await cog.leaderboard.callback(cog, i := FakeInteraction(), None, None)
    screen = await show_board(i.followups[0]["view"], "hs")
    text = layout_text(screen)
    assert "Highest headshot %" in text and "Head/shots" in text
    assert "300/1,000" in text and "30.0%" in text and "% of shots" in text
    assert text.index("amy#EU2") < text.index("BoB#NA1")
    screen = await show_board(screen, "hs_low")
    text = layout_text(screen)
    assert "Lowest headshot %" in text and text.index("BoB#NA1") < text.index("amy")


# ---------------- Linked accounts (/link) ----------------


async def link(cog, name="HeyGMoney", tag="Broke", puuid="vp"):
    from butterbot.features.riot.rules import Link

    await cog.bot.riot_links.save(Link(1, name, tag, puuid, "na"))


async def test_stats_without_a_name_shows_your_linked_account(cog):
    await link(cog)
    cog.service = Service(await saved_report())
    await cog.stats.callback(cog, FakeInteraction(), None, None, None, None)
    assert cog.service.asked == [("HeyGMoney", "Broke", "na", "act")]


async def test_stats_without_a_name_or_a_link_says_how_to_name_one(cog):
    cog.service = Service(await saved_report())
    i = FakeInteraction()
    await cog.stats.callback(cog, i, None, None, None, None)
    assert i.modals == [] and cog.service.asked == []  # no form, no lookup
    [reply] = i.sent
    text = layout_text(reply["view"])
    assert reply["ephemeral"] and "## 🎮 Which Riot account?" in text
    assert "You haven't linked a Riot account" in text
    assert "`/valorant stats name:Sam tag:NA1`" in text
    assert "`/link name:Sam tag:NA1`" in text


async def test_mmr_with_half_a_riot_id_asks_for_the_rest(cog):
    i = FakeInteraction()
    await cog.mmr.callback(cog, i, "Amy", None, None, None)
    text = layout_text(i.sent[0]["view"])
    assert "Add the **tag** too" in text
    assert "`/valorant mmr name:Amy tag:NA1`" in text
    assert "`/link" in text  # no link yet: offers one


async def test_half_a_riot_id_with_a_link_points_to_the_link(cog):
    await link(cog)
    i = FakeInteraction()
    await cog.stats.callback(cog, i, "Amy", None, None, None)
    text = layout_text(i.sent[0]["view"])
    assert "Or leave both out: `/valorant stats` shows your linked account" in text
    assert "/link" not in text  # never offers to replace it


async def test_the_forms_save_box_links_before_showing(cog):
    """The form (still /tft stats' way to ask) links when its box is ticked."""
    from butterbot.features.riot.accounts import with_account
    from butterbot.features.riot.rules import Found
    from butterbot.features.riot.service import Game
    from tests.fakes import fill

    async def find(name, tag, region):
        return Found("Amy", "EU2", "vp", "eu")

    shown = []

    async def run(answered, name, tag, region, link):
        shown.append((name, tag))
        await answered.followup.send("shown")

    cog.bot.riot_links.register("valorant", Game(find, None))
    i = FakeInteraction()
    links = cog.bot.riot_links
    await with_account(i, links, "valorant", "Amy", None, None, run)  # half typed
    [form] = i.modals
    assert form.name.default == "Amy"
    fill(form, "name", "amy")
    fill(form, "tag", "eu2")
    fill(form, "region", "")
    form.save._value = True
    answered = FakeInteraction()
    await form.on_submit(answered)
    assert (await cog.bot.riot_links.get(1)).riot_id == "Amy#EU2"
    assert answered.deferred and shown == [("amy", "eu2")]  # answered, then shown


async def test_a_linked_player_who_renamed_is_followed(cog):
    await link(cog)
    cog.service = Service([PlayerNotFound(), await saved_report()])

    async def renamed(puuid):
        assert puuid == "vp"
        return ("NewName", "Broke")

    cog.service.renamed = renamed
    await cog.stats.callback(cog, FakeInteraction(), None, None, None, None)
    assert [a[:2] for a in cog.service.asked] == [
        ("HeyGMoney", "Broke"),
        ("NewName", "Broke"),
    ]


async def test_a_typed_name_that_isnt_found_isnt_followed(cog):
    await link(cog)
    cog.service = Service(PlayerNotFound())
    i = FakeInteraction()
    await cog.stats.callback(cog, i, "HeyGMoney", "Broke", None, None)
    assert len(cog.service.asked) == 1 and i.followups[0]["ephemeral"]


async def test_mmr_without_a_name_shows_your_linked_account(cog):
    await link(cog)
    cog.service = Service(mmr=mmr_report([12, -14]))
    await cog.mmr.callback(cog, FakeInteraction(), None, None, None, None)
    assert cog.service.asked[0][:3] == ("mmr", "HeyGMoney", "Broke")
