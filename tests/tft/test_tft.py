"""TFT: saved games, totals, ranks, names, lookups and the /tft stats screens,
on sample matches in the shape of Riot's tft-match-v1."""

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import discord
import pytest

from butterbot.core import lasting, layout
from butterbot.features.tft import breakdowns, names, rules, views
from butterbot.features.tft.api import (
    LATER,
    NOW,
    KeyExpired,
    Limiter,
    PlayerNotFound,
    RateLimited,
)
from butterbot.features.tft.repository import TftRepository
from butterbot.features.tft.service import NoGames, TftService, _build_names
from tests.fakes import (
    FakeInteraction,
    FakeUser,
    items,
    layout_text,
    pick,
    press,
    press_as,
    redrawn,
)

T0 = datetime(2026, 12, 1, 20, 0, tzinfo=UTC)
NAMES = {
    "TFT17_Bruiser": "Bruiser",
    "TFT17_Sniper": "Sniper",
    "TFT17_Jinx": "Jinx",
    "TFT17_Vi": "Vi",
    "TFT_Item_InfinityEdge": "Infinity Edge",
    "TFT17_Augment_Uplink": "Cybernetic Uplink",
}


def participant(puuid, place, level=8, big="TFT17_Bruiser", units=None):
    return {
        "puuid": puuid,
        "riotIdGameName": puuid.title(),
        "riotIdTagline": "NA1",
        "placement": place,
        "level": level,
        "gold_left": 3,
        "last_round": 30,
        "total_damage_to_players": 100,
        "augments": ["TFT17_Augment_Uplink"],
        "traits": [
            {"name": "TFT17_Sniper", "num_units": 2, "style": 1},
            {"name": big, "num_units": 6, "style": 3},
            {"name": "TFT17_Inactive", "num_units": 1, "style": 0},
        ],
        "units": units
        or [
            {"character_id": "TFT17_Vi", "itemNames": [], "rarity": 1, "tier": 2},
            {
                "character_id": "TFT17_Jinx",
                "itemNames": ["TFT_Item_InfinityEdge"],
                "rarity": 4,
                "tier": 3,
            },
        ],
    }


def raw_match(match_id, hours_ago, my_place, queue=1100, big="TFT17_Bruiser"):
    """A game "me" played, 8 players; the others fill the other places."""
    others = [p for p in range(1, 9) if p != my_place]
    people = [participant("me", my_place, big=big)] + [
        participant(f"p{place}", place) for place in others
    ]
    return {
        "metadata": {
            "match_id": match_id,
            "participants": [p["puuid"] for p in people],
        },
        "info": {
            "game_datetime": (T0 - timedelta(hours=hours_ago)).timestamp() * 1000,
            "game_length": 1980.4,
            "queue_id": queue,
            "tft_set_number": 17,
            "participants": people,
        },
    }


class FakeApi:
    def __init__(self, games, league=None) -> None:
        self.games = {g["metadata"]["match_id"]: g for g in games}
        self.order = [g["metadata"]["match_id"] for g in games]  # newest first
        self.league_entries = league if league is not None else []
        self.asked: list[str] = []

    async def account(self, name, tag, region):
        if name == "nobody":
            raise PlayerNotFound("account")
        return {"puuid": "me", "gameName": "Me", "tagLine": "NA1"}

    async def match_ids(self, puuid, region, count=20, priority=NOW):
        return self.order[:count]

    async def match(self, match_id, region, priority=NOW):
        self.asked.append(match_id)
        answer = self.games[match_id]
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def league(self, puuid, region, priority=NOW):
        if isinstance(self.league_entries, Exception):
            raise self.league_entries
        return self.league_entries


GAMES = [
    raw_match("m1", 1, 1),
    raw_match("m2", 2, 3),
    raw_match("m3", 3, 6, queue=1090),  # a normal game
    raw_match("m4", 4, 2, big="TFT17_Mage"),
    raw_match("m5", 5, 8),
]
GOLD = [{"queueType": "RANKED_TFT", "tier": "GOLD", "rank": "II",
         "leaguePoints": 45, "wins": 20, "losses": 22}]  # fmt: skip


@pytest.fixture
async def service(db):
    repo = TftRepository(db)
    await repo.replace_names(NAMES)
    return TftService(FakeApi(GAMES, GOLD), repo)


# ---------------- Rules ----------------


def test_a_saved_game_keeps_what_the_screens_need():
    game = rules.compact_game(raw_match("m1", 1, 3))
    assert game["id"] == "m1" and game["queue"] == 1100 and game["set"] == 17
    assert game["started_at"] == "2026-12-01 19:00:00" and game["length"] == 1980
    assert [p["place"] for p in game["players"]] == list(range(1, 9))
    me = rules.player_in(game, "me")
    assert me["name"] == "Me" and me["place"] == 3
    assert me["traits"] == [["TFT17_Bruiser", 6, 3], ["TFT17_Sniper", 2, 1]]
    assert me["units"][1] == ["TFT17_Jinx", 3, ["TFT_Item_InfinityEdge"], 4]
    assert rules.compact_game({"metadata": {}, "info": {}}) is None


def test_comp_names_and_tidy_fallbacks():
    me = rules.player_in(rules.compact_game(raw_match("m1", 1, 3)), "me")
    assert rules.comp(me, NAMES) == "6 Bruiser • 2 Sniper"
    assert rules.comp(me, {}) == "6 Bruiser • 2 Sniper"  # tidied ids
    assert rules.tidy("TFT17_MissFortune") == "Miss Fortune"
    assert rules.tidy("TFT_Item_InfinityEdge") == "Infinity Edge"
    assert rules.tidy("TFT17_Augment_Uplink") == "Uplink"
    # Set 19's ids, before Community Dragon names them
    assert rules.tidy("DA_Nasus19") == "Nasus"
    assert rules.tidy("DA_19_Ahri") == "Ahri"
    assert rules.tidy("DA_KDA19_Emblem") == "KDA Emblem"
    assert rules.tidy("DA_Akali_TrueDamage19_UniqueTrait") == "Akali True Damage"
    assert rules.tidy("DA_DrMundo19") == "Dr Mundo"


def test_comps_group_by_their_two_biggest_traits():
    games = [rules.compact_game(g) for g in GAMES]
    found = rules.comps(games, "me")
    assert [c.key for c in found] == [
        ("TFT17_Bruiser", "TFT17_Sniper"),
        ("TFT17_Mage", "TFT17_Sniper"),
    ]
    big = found[0]
    assert big.totals.placements == (1, 3, 6, 8) and len(big.games) == 4
    assert [(u.unit, u.totals.games) for u in big.core()] == [
        ("TFT17_Jinx", 4),
        ("TFT17_Vi", 4),
    ]
    assert big.units[0].items == (("TFT_Item_InfinityEdge", 4),)
    assert rules.best_comp(found) is big  # the Mage comp has only 1 game
    assert rules.comp_label(big.key, NAMES) == "Bruiser • Sniper"
    # a different size of the same traits is the same comp
    smaller = rules.player_in(games[0], "me") | {
        "traits": [["TFT17_Bruiser", 4, 2], ["TFT17_Sniper", 3, 2]]
    }
    assert rules.comp_key(smaller) == big.key


def test_units_count_games_three_stars_and_items():
    games = [rules.compact_game(g) for g in GAMES]
    jinx, vi = rules.units(games, "me")
    assert jinx.unit == "TFT17_Jinx" and jinx.totals.games == 5
    assert jinx.three_stars == 5 and jinx.items == (("TFT_Item_InfinityEdge", 5),)
    assert vi.three_stars == 0 and vi.items == ()
    assert rules.units(games, "nobody") == []


def test_totals_count_places():
    games = [rules.compact_game(raw_match(f"g{p}", p, p)) for p in (1, 4, 5, 1, 8)]
    t = rules.totals(games, "me")
    assert t.placements == (1, 4, 5, 1, 8) and t.games == 5
    assert t.average == pytest.approx(3.8)
    assert (t.top_four, t.firsts, t.top_four_rate) == (3, 2, 60.0)
    assert t.spread() == [2, 0, 0, 1, 1, 0, 0, 1]
    assert rules.totals([], "me").average is None


def test_ranks_and_queues():
    gold = rules.parse_rank(GOLD)
    assert (gold.label, gold.lp, gold.games) == ("Gold II", 45, 42)
    master = rules.parse_rank([{"queueType": "RANKED_TFT", "tier": "MASTER",
                                "rank": "I", "leaguePoints": 120}])  # fmt: skip
    assert master.label == "Master"
    assert rules.parse_rank([{"queueType": "RANKED_TFT_TURBO"}]) is None
    assert rules.parse_rank(None) is None
    assert rules.queue_name(1160) == "Double Up" and rules.queue_name(9) == "TFT"
    assert rules.in_queue({"queue": 1090}, "all")
    assert not rules.in_queue({"queue": 1090}, "ranked")


def test_names_come_from_every_set_and_items():
    data = {
        "items": [{"apiName": "TFT_Item_InfinityEdge", "name": "Infinity Edge"}],
        "setData": [{"champions": [{"apiName": "TFT17_Jinx", "name": "Jinx"}],
                     "traits": [{"apiName": "TFT17_Sniper", "name": "Sniper"}],
                     "augments": ["TFT17_Augment_Uplink"]}],
        "sets": {"13": {"champions": [{"apiName": "TFT13_Vi", "name": "Vi"}],
                        "traits": []}},
    }  # fmt: skip
    assert names.build(json.dumps(data).encode()) == {
        "TFT_Item_InfinityEdge": "Infinity Edge",
        "TFT17_Jinx": "Jinx",
        "TFT17_Sniper": "Sniper",
        "TFT13_Vi": "Vi",
    }


async def test_names_are_built_in_their_own_process():
    data = {"items": [{"apiName": "A", "name": "Alpha"}]}
    assert await _build_names(json.dumps(data).encode()) == {"A": "Alpha"}
    assert await _build_names(b"not json") == {}  # logged, nothing kept


def test_the_limiter_keeps_to_both_windows_and_a_reserve():
    now = [0.0]
    limiter = Limiter(limits=((2, 1.0), (4, 10.0)), reserve=1, clock=lambda: now[0])
    limiter._sent = [0.0, 0.0]
    assert limiter._delay(NOW) == pytest.approx(1.0)  # 2 a second
    now[0] = 1.0
    limiter._sent = [0.0, 0.0, 1.0]
    assert limiter._delay(NOW) == 0  # 4th of 4 in 10 s
    assert limiter._delay(LATER) == pytest.approx(9.0)  # background keeps 1 back
    limiter.pause(30)  # Riot said 429
    assert limiter._delay(NOW) == pytest.approx(30.0)


# ---------------- Lookups ----------------


async def test_a_lookup_saves_games_once_and_counts_the_queue(service):
    report = await service.stats("me", "na1", "na", "ranked")
    assert [g["id"] for g in report.games] == ["m1", "m2", "m4", "m5"]  # no normal
    assert report.totals.placements == (1, 3, 2, 8)
    assert (report.name, report.tag, report.rank.label) == ("Me", "NA1", "Gold II")
    assert service.api.asked == ["m1", "m2", "m3", "m4", "m5"]
    assert report.names["TFT17_Jinx"] == "Jinx"

    service.api.asked.clear()
    again = await service.stats("me", "na1", "na", "all")
    assert service.api.asked == []  # every game was saved
    assert len(again.games) == 5
    assert await service.repo.search_names("m") == ["Me"]  # as Riot writes it
    assert await service.saved_game("m3") is not None


async def test_a_busy_api_shows_the_games_it_has(db):
    api = FakeApi(GAMES[:2] + [raw_match("m3", 3, 5)], GOLD)
    api.games["m2"] = RateLimited(5)
    service = TftService(api, TftRepository(db))
    report = await service.stats("me", "na1", "na", "ranked")
    assert [g["id"] for g in report.games] == ["m1"] and report.missing == 2


async def test_no_games_and_no_rank(db):
    api = FakeApi([raw_match("m3", 3, 6, queue=1090)], PlayerNotFound("league"))
    service = TftService(api, TftRepository(db))
    with pytest.raises(NoGames, match="no Ranked games"):
        await service.stats("me", "na1", "na", "ranked")
    report = await service.stats("me", "na1", "na", "normal")
    assert report.rank is None
    with pytest.raises(PlayerNotFound):
        await service.stats("nobody", "na1", "na", "ranked")


# ---------------- Screens ----------------


async def test_overview_shows_placements_and_the_best_comp(service):
    report = await service.stats("me", "na1", "na", "all")
    page = views.overview_page(
        report,
        rules.comps(report.games, report.puuid),
        rules.units(report.games, report.puuid),
    )
    fields = blocks(page)
    assert page.headline == "`Gold II` `45 LP` • 42 ranked games this set"
    assert page.name.startswith("Overview • ")
    numbers = fields["📈 Numbers"]
    assert "Avg place  4.0" in numbers and "Top 4  60%" in numbers
    assert "Wins       1" in numbers and "Win %  20%" in numbers
    chart = fields["📊 Every place"].split("\n")
    assert chart[1] == "\u001b[32m1st  ▰  1\u001b[0m"  # top 4: green
    assert chart[4] == "\u001b[32m4th  ▱  0\u001b[0m"
    assert chart[8].startswith("\u001b[31m8th")  # the rest: red
    assert fields["📅 Last 5 (newest first)"] == "`1` `3` `6` `2` `8`"
    assert fields["🔁 Most played"] == (
        "Comp **Bruiser • Sniper** • 4 games • avg 4.5 • 50% top 4\n"
        "Unit **Jinx** • 5 games • avg 4.0 • 60% top 4\n"
        "⭐ Best **Bruiser • Sniper** • 4 games • avg 4.5 • 50% top 4"
    )


def blocks(page) -> dict[str, str]:
    """A page's labelled parts: {label: its lines}."""
    found = {}
    for item in page.body:
        content = getattr(item, "content", "")
        if content.startswith("**"):
            label, _, rest = content.partition("\n")
            found[label.strip("*")] = rest
    return found


def menus(view) -> list[discord.ui.Select]:
    return [c for c in items(view) if isinstance(c, discord.ui.Select)]


def buttons(view) -> list[str]:
    return [c.label for c in items(view) if isinstance(c, discord.ui.Button)]


def screen(report, service, **kw) -> views.TftStatsScreen:
    view = views.TftStatsScreen(
        report, owner_id=None, load_game=service.saved_game, **kw
    )
    view.redraw()
    return view


async def test_someone_elses_click_opens_their_own_copy(service):
    from butterbot.core.views import COPY_TIMEOUT

    report = await service.stats("me", "na1", "na", "ranked")
    view = views.TftStatsScreen(report, owner_id=1, load_game=service.saved_game)
    view.redraw()
    await press_as(view, "Comps", i := FakeInteraction(FakeUser(2)))
    [copy] = i.sent
    mine = copy["view"]
    assert copy["ephemeral"] and (mine.owner_id, mine.timeout) == (2, COPY_TIMEOUT)
    assert mine.tab == "comps" and view.tab == "overview" and not i.edits
    assert layout_text(mine).startswith("## ")


async def test_matches_open_a_games_board(service):
    report = await service.stats("me", "na1", "na", "ranked")
    view = screen(report, service)
    await press(view, "Matches", FakeInteraction())
    page = layout_text(view)
    assert page.startswith("## 📜 Me#NA1\n-# Matches\n")
    assert "🏁 `Place  Top trait  Lv`\n🥇 `1st    6 Bruiser   8`" in page
    [menu] = menus(view)
    assert [o.value for o in menu.options] == ["m1", "m2", "m4", "m5"]

    hit = FakeInteraction(values=["m2"])
    await pick(view, "m2", hit)
    assert hit.edits[-1]["embed"] is None  # a V2 board, not an embed
    board = layout_text(view)
    assert board.startswith("## 🎮 Ranked • 33 min\n🥉 **3rd place**")
    assert "🥉 **➤ 3rd │ Me#NA1** │ Level 8" in board
    assert "Jinx ⭐⭐⭐ (Infinity Edge)" in board
    assert board.count("Level ") == 8
    [card] = [c for c in view.children if isinstance(c, discord.ui.Container)]
    [inside] = [c for c in card.walk_children() if isinstance(c, discord.ui.Select)]
    assert [o.value for o in inside.options if o.default] == ["m2"]  # in the card

    back = FakeInteraction()
    await press(view, "Matches", back)
    assert view.picked is None and "\n-# Matches\n" in layout_text(view)


async def test_last_game_shows_the_newest_board(service):
    report = await service.stats("me", "na1", "na", "ranked")
    view = screen(report, service)
    assert buttons(view) == [
        "Overview", "Comps", "Units", "Matches", "Last game", "tactics.tools",
    ]  # fmt: skip
    await press(view, "Last game", FakeInteraction())
    text = layout_text(view)
    assert text.startswith("## 🎮 Ranked") and "🥇 **1st place**" in text
    assert "**➤ 1st │ Me#NA1**" in text
    [card] = [c for c in view.children if isinstance(c, discord.ui.Container)]
    assert card.accent_colour == views.Color.SUCCESS  # a top 4 finish


async def test_refresh_redraws_with_the_new_report(service):
    report = await service.stats("me", "na1", "na", "ranked")
    calls = []

    async def refresh(view, interaction):
        calls.append(view.key)
        view.update_report(await service.stats("me", "na1", "na", "ranked"))
        await view.show(interaction)

    view = screen(report, service, refresh=refresh)
    view.tab, view.picked = "comps", "0"
    await press(view, "Refresh", FakeInteraction())
    assert calls == [("tft", "me", "na1", "na")]
    assert view.tab == "comps" and view.picked is None


async def test_comps_and_units_tabs(service):
    report = await service.stats("me", "na1", "na", "all")
    view = screen(report, service)

    await press(view, "Comps", FakeInteraction())
    page = layout_text(view)
    assert page.startswith("## 🧩 Me#NA1\n-# Comps\n")
    assert "**Bruiser • Sniper**\n`4 games` `Avg 4.5` `Top 4 50%` `Wins 1`" in page
    [menu] = menus(view)
    assert [o.label for o in menu.options] == ["Bruiser • Sniper", "Mage • Sniper"]

    await pick(view, "0", FakeInteraction(values=["0"]))
    comp = view.current()
    fields = blocks(comp)
    assert comp.name == "Comps • Bruiser • Sniper"
    assert fields["🛡️ Core units"].startswith(
        "**Jinx** `4 of 4`\n-# Infinity Edge ×4\n**Vi** `4 of 4`"
    )
    assert (
        fields["📅 Games (newest first)"].splitlines()[1] == "🥇 `1st    6 Bruiser   8`"
    )
    assert "1st  ▰  1" in fields["📊 Every place"]
    assert "Avg place  4.5" in fields["📈 Numbers"]

    await press(view, "Comps", FakeInteraction())
    assert view.picked is None and "\n-# Comps\n" in layout_text(view)

    await press(view, "Units", FakeInteraction())
    units = view.current()
    assert units.name == "Units"
    fields = blocks(units)
    table = units.body[0].content.splitlines()
    assert table[1].split() == ["Unit", "Games", "Avg", "Top", "4", "3★"]
    assert table[2].split() == ["Jinx", "5", "4.0", "60%", "5"]
    assert table[3].split()[-1] == "-"  # never reached 3 stars
    assert fields["🧰 Most built items"].startswith("**Jinx** Infinity Edge ×5")
    assert not menus(view)


async def test_a_game_that_isnt_saved_is_refused(service):
    report = await service.stats("me", "na1", "na", "ranked")

    async def nothing(match_id):
        return None

    view = views.TftStatsScreen(report, owner_id=None, load_game=nothing)
    view.tab = "matches"
    view.redraw()
    hit = FakeInteraction(values=["m1"])
    await pick(view, "m1", hit)
    assert not hit.edits and "isn't saved" in hit.sent[-1]["embed"].description


def test_places_read_naturally():
    assert [views.ordinal(n) for n in (1, 2, 3, 4, 8)] == [
        "1st", "2nd", "3rd", "4th", "8th"
    ]  # fmt: skip


async def test_a_failed_rank_lookup_keeps_the_saved_rank(db):
    repo = TftRepository(db)
    service = TftService(FakeApi(GAMES, GOLD), repo)
    await service.stats("me", "na1", "na", "ranked")  # saves Gold II
    service.api.league_entries = RateLimited(3)
    report = await service.stats("me", "na1", "na", "ranked")
    assert report.rank is None and not report.rank_known
    assert views.overview_page(report, []).headline == "Rank unavailable right now"
    async with db.connection.execute("SELECT rank, lp FROM tft_players") as cursor:
        assert [tuple(r) for r in await cursor.fetchall()] == [("Gold II", 45)]


async def test_no_games_in_the_region_suggests_another(db):
    service = TftService(FakeApi([]), TftRepository(db))
    with pytest.raises(NoGames, match="no TFT games in NA.*`region`"):
        await service.stats("me", "na1", "na", "ranked")


async def test_games_without_the_player_are_no_games(db):
    stranger = raw_match("m9", 1, 2)
    for p in stranger["info"]["participants"]:
        p["puuid"] = "someone-" + p["puuid"]
    service = TftService(FakeApi([stranger]), TftRepository(db))
    with pytest.raises(NoGames, match="Try another `queue`"):
        await service.stats("me", "na1", "na", "all")


# ---------------- Leaderboard ----------------


def test_ranks_sort_by_tier_division_and_lp():
    assert rules.rank_score("Gold II", 45) > rules.rank_score("Gold III", 99)
    assert rules.rank_score("Platinum IV", 0) > rules.rank_score("Gold I", 99)
    assert rules.rank_score("Grandmaster", 600) > rules.rank_score("Master", 300)
    assert rules.rank_score("Master", 0) > rules.rank_score("Diamond I", 99)
    assert rules.rank_score(None, None) is None
    assert rules.rank_score("Wood V", 3) is None


async def test_the_leaderboard_and_the_rank_refresh(db):
    repo = TftRepository(db)
    await repo.save_player("Me", "NA1", "na", "me", "Gold II", 45)
    await repo.save_player("Pro", "EUW", "euw", "pro", "Master", 120)
    await repo.save_player("New", "NA1", "na", "new", None, None)
    service = TftService(FakeApi(GAMES, GOLD), repo)
    board = await service.leaderboard()
    assert [(p["name"], p["tag"]) for p in board] == [("Pro", "EUW"), ("Me", "NA1")]

    # Riot now says Gold II for everyone; 'New' gets ranked too
    result = await service.refresh_ranks()
    assert (result.updated, result.kept, result.stopped) == (3, 0, False)
    board = await service.leaderboard()
    assert [p["rank"] for p in board] == ["Gold II"] * 3

    service.api.league_entries = RateLimited(5)
    assert (await service.refresh_ranks()).stopped

    # An expired key fails every request alike: one try, every rank kept
    service.api.league_entries = KeyExpired("status 401")
    result = await service.refresh_ranks()
    assert (result.updated, result.kept, result.stopped) == (0, 0, True)
    assert [p["rank"] for p in await service.leaderboard()] == ["Gold II"] * 3


async def test_the_leaderboard_pages_and_medals(db):
    players = [
        {"name": f"P{i}", "tag": "NA1", "rank": "Gold I", "lp": 99 - i,
         "updated_at": "2026-12-01 20:00:00"}
        for i in range(12)
    ]  # fmt: skip
    post = layout_text(views.board_post(players, 0))  # the nightly post
    assert "❔ ` 1  Gold I  99` P0#NA1\n" in post  # rank icon, box, name
    assert not any(m in post for m in "🥇🥈🥉")  # the place is in the box
    assert "❔ `10  Gold I  90` P9#NA1\n" in post
    assert "-# Page 1/2 • 12 players • Ranks updated <t:" in post
    assert "No ranked players" in layout_text(views.board_post([], 0))

    async def render(interaction, owner, state):
        return views.leaderboard_post(players, owner, layout.page_number(state))

    lasting.register(SimpleNamespace(add_dynamic_items=lambda *_: None), views.LIST_KEY,
                     render)  # fmt: skip
    screen = views.leaderboard_post(players, 7, 0)  # /tft leaderboard, for user 7
    assert "-# Page 1/2 • 12 players • Ranks updated <t:" in layout_text(screen)
    await press(screen, "Next", i := FakeInteraction(FakeUser(7)))
    text = layout_text(screen := redrawn(i))
    assert "❔ `11  Gold I  89` P10#NA1" in text and "P0#" not in text
    assert "Page 2/2" in text
    await press(screen, "Previous", other := FakeInteraction(FakeUser(8)))
    assert not other.original_edits  # the owner's screen stays as it is
    [copy] = other.followups  # someone else gets their own, privately
    assert copy["ephemeral"] and "Page 1/2" in layout_text(copy["view"])


async def test_a_wrong_region_keeps_the_saved_rank_and_region(db):
    repo = TftRepository(db)
    service = TftService(FakeApi(GAMES, GOLD), repo)
    await service.stats("me", "na1", "na", "ranked")
    service.api.league_entries = []  # br1 doesn't know them: looks unranked
    report = await service.stats("me", "na1", "br", "ranked")
    assert report.region == "na" and not report.rank_known
    [saved] = await repo.players()
    assert (saved["region"], saved["rank"], saved["lp"]) == ("na", "Gold II", 45)


async def test_a_renamed_player_is_listed_once(db):
    repo = TftRepository(db)
    await repo.save_player("Old", "NA1", "na", "me", "Gold II", 45)
    await repo.save_player("New", "NA1", "na", "me", "Gold I", 10)
    [saved] = await repo.players()
    assert (saved["name"], saved["rank"]) == ("New", "Gold I")


async def test_the_refresh_keeps_a_newer_rank_from_a_lookup(db):
    repo = TftRepository(db)
    await repo.save_player("Me", "NA1", "na", "me", "Gold I", 10)
    # the refresh started before the lookup that saved Gold I
    await repo.save_ranks([(("me", "na1"), "Silver I", 0)], "2000-01-01 00:00:00")
    [saved] = await repo.players()
    assert saved["rank"] == "Gold I"


def test_the_place_chart_has_a_bar_per_game_up_to_ten():
    def rows(*places):
        text = breakdowns.spread_chart(rules.Totals(places))
        return [re.sub(r"\x1b\[\d+m", "", r) for r in text.splitlines()[1:-1]]

    small = rows(1, 1, 1, 2, 8, 8)
    assert small[:3] == ["1st  ▰▰▰  3", "2nd  ▰▱▱  1", "3rd  ▱▱▱  0"]
    big = rows(*((1,) * 25 + (2,) * 5 + (8,)))
    assert big[0] == "1st  " + "▰" * 10 + "  25"
    assert big[1] == "2nd  " + "▰" * 2 + "▱" * 8 + "   5"
    assert big[7] == "8th  ▰" + "▱" * 9 + "   1"  # one game still shows


def test_a_crowded_board_fits_on_one_message():
    long_units = [[f"Unit{i}" * 4, 3, ["Item" * 8] * 3, 5] for i in range(10)]
    game = {
        "queue": 1100,
        "length": 2000,
        "players": [
            {"puuid": f"p{n}", "name": f"Player{n}", "tag": "NA1", "place": n,
             "level": 9, "traits": [], "units": long_units}
            for n in range(1, 9)
        ],
    }  # fmt: skip
    card = views.board_card(game, "p3", {})
    shown = [i for i in card.walk_children() if isinstance(i, discord.ui.TextDisplay)]
    assert (
        sum(len(i.content) for i in shown) <= views.layout.MAX_TEXT
    )  # as Discord counts
    assert layout_text([card]).count("Level 9") == 8  # every player still shows


async def test_the_comp_menu_is_inside_the_card(service):
    view = screen(await service.stats("me", "na1", "na", "ranked"), service)
    await press(view, "Comps", FakeInteraction())
    [card] = [c for c in view.children if isinstance(c, discord.ui.Container)]
    assert any(isinstance(c, discord.ui.Select) for c in card.walk_children())


async def test_two_lookups_of_one_player_download_each_game_once(service):
    await asyncio.gather(
        service.stats("me", "na1", "na", "ranked"),
        service.stats("me", "na1", "na", "ranked"),
    )
    assert sorted(service.api.asked) == ["m1", "m2", "m3", "m4", "m5"]


async def test_no_region_uses_the_players_saved_one(service):
    report = await service.stats("me", "na1", None, "ranked")
    assert report.region == "na"  # never seen: NA
    await service.repo.save_player("Me", "NA1", "euw", "me", "Gold II", 45)
    regions = []
    ids = service.api.match_ids

    async def match_ids(puuid, region, *args, **kwargs):
        regions.append(region)
        return await ids(puuid, region, *args, **kwargs)

    service.api.match_ids = match_ids
    await service.stats("me", "na1", None, "ranked")
    assert regions == ["euw"]


async def test_every_tft_table_fits_a_thread(service):
    from butterbot.core import embeds
    from tests.valorant.test_tabs import _code_lines

    report = await service.stats("me", "na1", "na", "all")
    view = screen(report, service)
    texts = []
    for tab in ("overview", "comps", "units", "matches", "last"):
        view.tab, view.picked = tab, None
        view.redraw()
        texts.append(layout_text(view))
    view.tab, view.picked = "comps", "0"
    view.redraw()
    texts.append(layout_text(view))
    lines = [line for text in texts for line in _code_lines(text)]
    assert lines
    assert not [line for line in lines if len(line) > embeds.TABLE_WIDTH]
