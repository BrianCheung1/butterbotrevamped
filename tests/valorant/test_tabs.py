"""/valorant stats Maps, Agents and Weapons tabs, and one map's or agent's page."""

import re

import discord
import pytest

from butterbot.core import embeds, layout
from butterbot.core.layout import ICON_ROW
from butterbot.features.valorant import breakdowns, rules, views
from tests.fakes import (
    FakeInteraction,
    FakeUser,
    items,
    layout_text,
    page_parts,
    press_as,
)
from tests.valorant.test_live_sync import FakeApi, load_all, v4
from tests.valorant.test_rounds import kill, rnd


@pytest.fixture
def games_repo(db):
    from butterbot.features.valorant.repository import GameRepository

    return GameRepository(db)


def played(match_id, hours_ago, map_name, agent, won=True, rounds=True):
    """A game "me" (Red) played: Red won 13-5 or lost 5-13."""
    raw = v4(match_id, hours_ago, won=13 if won else 5, lost=5 if won else 13)
    raw["metadata"]["map"]["name"] = map_name
    raw["players"][0]["agent"]["name"] = agent
    if rounds:
        winner = "Red" if won else "Blue"
        raw["rounds"] = [
            rnd(0, winner, "Attacker" if won else "Defender", guns={"me": "Vandal"}),
            rnd(12, winner, "Defender" if won else "Attacker", guns={"me": "Phantom"}),
        ]
        raw["kills"] = [
            kill(0, 100, "me", "you", gun="Vandal"),
            kill(12, 100, "me", "you", gun="Phantom"),
            kill(12, 900, "you", "me", gun="Sheriff"),
        ]
    return raw


GAMES = [
    played("a", 1, "Ascent", "Jett"),
    played("b", 2, "Ascent", "Jett"),
    played("c", 3, "Ascent", "Sova", won=False),
    played("d", 4, "Bind", "Jett"),
    played("e", 5, "Bind", "Sova", won=False),
]


async def report_for(games_repo, games=GAMES):
    return await load_all(FakeApi(games), games_repo)


def names(page):
    return list(page_parts(page))


def labels(view):
    return [getattr(c, "label", None) or getattr(c, "placeholder", None)
            for c in controls(view)]  # fmt: skip


def controls(view):
    """The screen's buttons and menus, in order (drawn fresh)."""
    if not view.children:
        view.redraw()
    return [
        c for c in items(view) if isinstance(c, discord.ui.Button | discord.ui.Select)
    ]


async def test_tabs_row_and_the_overview(games_repo):
    report = await report_for(games_repo)
    view = views.StatsScreen(report, owner_id=1)
    assert labels(view)[:6] == [
        "Overview",
        "Playstyle",
        "Maps",
        "Agents",
        "Weapons",
        "Matches",
    ]
    overview = view.current()
    fields = page_parts(overview)
    assert not any(n in fields for n in ("🧭 Rounds", "👥 Party & lobby"))
    most = fields["🔁 Most played"].splitlines()
    assert most[0] == "Map **Ascent** • 3 games • 67% wins • ACS 300"
    assert most[1].startswith("Agent **")
    assert (
        names(overview).index("🔁 Most played") == names(overview).index("⭐ Best") - 1
    )
    best = fields["⭐ Best"].splitlines()
    assert best[0] == "Map **Ascent** • 3 games • 67% wins • ACS 300"
    assert best[1].startswith("Agent **")
    assert fields["🔥 Longest streaks"] == "**2W** • 🧊 **1L**"
    view.tab = "playstyle"  # openers, party and rounds have their own tab
    fields = page_parts(view.current())
    assert "Pistols   60%" in fields["🧭 Rounds"]  # 3 of 5 games won both
    openers = next(v for k, v in fields.items() if "Openers" in k)
    assert "a game" in openers and "MVP `5` • Top 3 `5`" in openers
    assert "Teammates traded your death" in openers
    assert "Rounds won by buy" not in fields["🧭 Rounds"]  # only pistol rounds here
    assert "Average rank • You **Gold 3**" in fields["👥 Party & lobby"]
    assert "Top agents" not in fields and "🗺️ Maps" not in fields


async def test_maps_tab_and_one_maps_page(games_repo):
    view = views.StatsScreen(await report_for(games_repo), owner_id=1)
    view.tab = "maps"
    view.redraw()
    maps = view.current()
    # One table, a row per map, under the picture (beside it, it'd wrap)
    assert names(maps) == ["📋 Every map"]
    assert maps.headline.startswith("⭐ Best **Ascent** • 3 games • 67% wins")
    rows = page_parts(maps)["📋 Every map"].splitlines()[
        2:4
    ]  # under "```ansi" and the header
    assert rows[0].startswith("\u001b[32mAscent ")  # green: won more
    assert rows[0].split()[1:3] == ["3", "67%"]
    assert rows[1].startswith("Bind ")  # 50%: no colour
    [card] = [c for c in view.children if isinstance(c, discord.ui.Container)]
    [picker] = [c for c in card.walk_children() if isinstance(c, discord.ui.Select)]
    assert [o.label for o in picker.options] == ["Ascent", "Bind"]  # in the card

    view.picked = "Ascent"
    view.redraw()
    page = view.current()
    assert (page.icon, page.name) == ("🗺️", "Ascent • Episode 9 Act 3")
    agents = page_parts(page)["🧑‍🚀 Agents"]
    # The face goes in front of each row (❔ until the emojis are loaded)
    assert agents.splitlines()[1].startswith("❔ `Jett ")
    assert agents.splitlines()[1].split()[2:4] == ["2", "100%"]
    assert "K/D/A `" in page_parts(page)["📈 Numbers"]
    assert "Vandal" in page_parts(page)["🔫 Top guns"]
    maps_button = next(c for c in controls(view) if getattr(c, "label", 0) == "Maps")
    assert not maps_button.disabled  # back to the list


async def test_agents_tab_and_one_agents_page(games_repo):
    view = views.StatsScreen(await report_for(games_repo), owner_id=1)
    view.tab, view.picked = "agents", "Sova"
    view.redraw()
    page = view.current()
    assert "`0W-2L` 0% in 2 games" in page.headline
    maps = page_parts(page)["🗺️ Maps"]
    assert "Ascent" in maps and "Bind" in maps and maps.startswith("```ansi\nMap ")


async def test_weapons_tab(games_repo):
    view = views.StatsScreen(await report_for(games_repo), owner_id=1)
    view.tab = "weapons"
    page = view.current()
    assert page.headline == "**10** kills in all • the % is each gun's share"
    lines = page.body[0].content.splitlines()
    assert lines[0:2] == [
        "**Phantom** `5 kills` 50%",
        "-# Main gun in 5 rounds • 3W-2L • 60% won",
    ]
    assert lines[2].startswith("**Vandal** `5 kills`")


async def test_switching_tabs_closes_the_open_map(games_repo):
    view = views.StatsScreen(await report_for(games_repo), owner_id=1)
    view.tab, view.picked = "maps", "Bind"
    view.redraw()
    from tests.fakes import FakeInteraction, press

    await press(view, "Agents", FakeInteraction())
    assert (view.tab, view.picked) == ("agents", None)


async def test_no_weapons_tab_or_rounds_without_round_data(games_repo):
    games = [played("x", 1, "Ascent", "Jett", rounds=False)]
    report = await report_for(games_repo, games)
    view = views.StatsScreen(report, owner_id=1)
    assert "Weapons" not in labels(view)
    assert "🧭 Rounds" not in names(view.current())
    view.tab = "maps"
    assert "full games not saved yet" in view.current().footnote


async def test_some_games_without_round_data_are_noted(games_repo):
    games = GAMES[:2] + [played("x", 9, "Bind", "Jett", rounds=False)]
    report = await report_for(games_repo, games)
    assert breakdowns.coverage_note(report.totals).startswith(
        "Rounds, sides, guns: 2 of 3 games"
    )
    # Round logs come with the same games: one note, not the count twice.
    footer = views.stats_overview(report).footnote
    assert footer.count("2 of 3 games") == 1
    assert "Rounds, guns, π, trades, buys: 2 of 3 games (more coming)" in footer
    report.period = "all"  # some may never come
    assert views.stats_overview(report).footnote.endswith(
        "Rounds, guns, π, trades, buys: 2 of 3 games (the rest aren't downloaded in full yet)"
    )


async def test_lines_say_which_games_their_rounds_come_from(games_repo):
    # Ascent: a, b with rounds, x without; Bind: d without rounds at all.
    games = GAMES[:2] + [
        played("x", 9, "Ascent", "Jett", rounds=False),
        played("y", 10, "Bind", "Jett", rounds=False),
    ]
    report = await report_for(games_repo, games)
    view = views.StatsScreen(report, owner_id=1)
    view.tab = "playstyle"
    assert "🧭 Rounds (from 2 of 4 games)" in names(view.current())

    view.tab = "maps"
    assert "guns, π, trades, buys: 2 of 4 games" in view.current().footnote

    view.picked = "Ascent"
    assert {"🧭 Rounds (from 2 of 3 games)", "🔫 Top guns (from 2 of 3 games)"} <= set(
        names(view.current())
    )


async def test_lines_with_every_game_downloaded_have_no_note(games_repo):
    report = await report_for(games_repo)
    view = views.StatsScreen(report, owner_id=1)
    view.tab = "maps"
    assert all("(from" not in v for v in page_parts(view.current()).values())


def test_best_needs_three_games():
    def t(wins, games):
        return rules.Totals(matches=games, wins=wins)

    assert breakdowns.best({"A": t(2, 4), "B": t(3, 3), "C": t(1, 1)})[0] == "B"
    assert breakdowns.best({"A": t(1, 2), "B": t(1, 1)}) is None  # too few games
    assert breakdowns.best({}) is None


def test_most_played_counts_games_and_breaks_ties_on_win_rate():
    def t(wins, games):
        return rules.Totals(matches=games, wins=wins)

    assert breakdowns.most_played({"A": t(1, 4), "B": t(3, 3)})[0] == "A"
    assert breakdowns.most_played({"A": t(1, 2), "B": t(2, 2)})[0] == "B"
    assert breakdowns.most_played({"A": t(0, 1)})[0] == "A"  # even one game
    assert breakdowns.most_played({}) is None


async def test_the_tabs_hint_moves_to_most_played_without_a_best(games_repo):
    games = [played("x", 1, "Ascent", "Jett"), played("y", 2, "Bind", "Sova")]
    page = views.stats_overview(await report_for(games_repo, games))
    assert "⭐ Best" not in names(page)  # nothing has 3 games yet
    assert "⭐ Best" not in layout_text(page.body)
    assert "🔁 Most played" in names(page)


async def test_a_maps_page_notes_only_its_own_games(games_repo):
    games = GAMES[:2] + [played("x", 9, "Bind", "Jett", rounds=False)]
    view = views.StatsScreen(await report_for(games_repo, games), owner_id=1)
    view.tab, view.picked = "maps", "Ascent"
    view.redraw()
    assert "of 3 games" not in (view.current().footnote or "")
    view.picked = "Bind"
    assert "full games not saved yet" in view.current().footnote


async def test_no_gun_promise_without_round_data(games_repo):
    games = [played(f"x{i}", i + 1, "Ascent", "Jett", rounds=False) for i in range(3)]
    report = await report_for(games_repo, games)
    footnote = views.stats_overview(report).footnote
    assert "every map and agent are in the tabs" in footnote


def test_gun_lines_keep_abilities_and_show_tiny_shares():
    t = rules.Totals(extras={"guns": {
        "Vandal": [300, 200, 100], "Ghost": [1, 5, 2], "Classic": [0, 1, 0],
        "Abilities": [4, 0, 0], "Melee": [1, 0, 0],
    }})  # fmt: skip
    lines = breakdowns.guns(t, n=1)
    assert lines[0] == (
        "**Vandal** `300 kills` 98%\n-# Main gun in 200 rounds • 100W-100L • 50% won"
    )
    assert lines[1:] == ["**Abilities** `4 kills` 1%", "**Melee** `1 kill` <1%"]
    assert breakdowns.guns_heading(t).startswith("**306** kills in all")
    assert not any("Classic" in line for line in breakdowns.guns(t))  # 1 round


def test_one_game_reads_as_one_game():
    assert (breakdowns.games(1), breakdowns.games(2)) == ("1 game", "2 games")


async def test_act_with_no_games_says_it_shows_the_last_act(games_repo):
    # Someone else's game today is in a newer act than any of "me"'s games.
    newer = rules.compact_game(v4("other", 0, season="e9a4"))
    await games_repo.save_games([newer])
    report = await report_for(games_repo)
    assert report.season == "e9a3" and report.current_act == "e9a4"
    text = views.stats_overview(report).headline
    assert "No games in Episode 9 Act 4 yet." in text
    assert "Showing Episode 9 Act 3, the last act they played (last game <t:" in text
    assert breakdowns.scope(report) == "Episode 9 Act 3 (last act played)"


async def test_current_act_has_no_note(games_repo):
    report = await report_for(games_repo)
    assert report.current_act is None
    assert "No games in" not in views.stats_overview(report).headline


async def test_matches_open_any_saved_games_scoreboard(games_repo):
    from tests.fakes import FakeInteraction, pick, press

    async def load(match_id):
        return (await games_repo.games([match_id])).get(match_id)

    report = await report_for(games_repo)
    view = views.StatsScreen(report, owner_id=None, load_game=load)
    view.tab = "matches"
    view.redraw()
    menu = next(c for c in controls(view) if isinstance(c, views.discord.ui.Select))
    assert [o.value for o in menu.options] == ["a", "b", "c", "d", "e"]
    assert menu.options[2].label == "❌ Ascent 5-13 • Sova"
    assert menu.options[2].description.startswith("K/D/A ")

    hit = FakeInteraction(values=["c"])
    await pick(view, "c", hit)
    assert hit.edits[-1]["view"] is view and hit.edits[-1]["embed"] is None
    text = layout_text(view)
    assert (
        "## Defeat 5-13\nAscent • Competitive • you were 🔴 Red" in text
        and "-# Played <t:" in text
    )
    # A card for the result, one per team in its colour, then "Your game".
    cards = [c for c in view.children if isinstance(c, discord.ui.Container)]
    assert [c.accent_colour for c in cards[1:3]] == [views.RED, views.BLUE]
    assert "**🔴 Red Team (5)" in layout_text(cards[1])
    assert "Matches" in labels(view)  # the controls sit under the cards
    menus = [c for c in cards[0].walk_children() if isinstance(c, discord.ui.Select)]
    assert [o.value for o in menus[0].options if o.default] == ["c"]  # game menu
    assert view.picked == "c"

    back = FakeInteraction()
    await press(view, "Matches", back)  # enabled while a game is open
    assert view.picked is None and "## 📜 me#NA1\n-# Matches" in layout_text(view)


async def test_a_game_that_isnt_saved_is_refused(games_repo):
    from tests.fakes import FakeInteraction, pick

    async def nothing(match_id):
        return None

    report = await report_for(games_repo)
    view = views.StatsScreen(report, owner_id=None, load_game=nothing)
    view.tab = "matches"
    view.redraw()
    hit = FakeInteraction(values=["a"])
    await pick(view, "a", hit)
    assert not hit.edits and "isn't saved yet" in hit.sent[-1]["embed"].description
    assert view.picked is None


async def test_no_game_menu_without_saved_games(games_repo):
    view = views.StatsScreen(await report_for(games_repo), owner_id=None)
    view.tab = "matches"
    view.redraw()
    assert not any(isinstance(c, views.discord.ui.Select) for c in controls(view))


async def test_last_game_and_a_picked_game_show_your_game(games_repo):
    report = await report_for(games_repo)
    view = views.StatsScreen(
        report, owner_id=1, load_game=lambda mid: games_repo.games([mid])
    )
    assert view.board is not None
    last = layout_text(view.board[-1]).split("\n", 1)[1]  # under "📊 Your game"
    assert last.startswith("First bloods `2` • First deaths `0`")
    assert "traded" not in last and "Planted" not in last
    assert "Rounds won after" not in last
    red = layout_text(view.board[1]).splitlines()[0]
    assert red == "**🔴 Red Team (13) • Avg Gold 3**"
    assert "Pistols   100%" in last and "Plants    0     Defuses  0" in last
    assert "a game" not in last  # one game: plants and defuses as they are

    summary = view._game_stats("c")  # a lost game
    assert "Pistols   0%" in summary
    assert view._game_stats("nope") is None


def test_no_your_game_without_a_summary():
    t = rules.Totals(matches=1)
    assert breakdowns.game_summary(t) is None


async def test_a_picked_game_without_report_details_uses_the_saved_game(games_repo):
    report = await report_for(games_repo)
    report.details.pop("c")
    view = views.StatsScreen(report, owner_id=1)
    game = (await games_repo.games(["c"]))["c"]
    assert not view._game_stats("c").startswith("First bloods")
    assert view._game_stats("c", game).startswith("First bloods `")


def test_team_headers_show_average_rank_and_parties():
    detail = rules.MatchDetail(
        {}, {}, {}, {},
        {"a": 14, "b": 16, "c": 0, "d": None, "e": 15},
        {"a": "p1", "b": "p1", "c": "p2", "d": "p2", "e": "p2"},
    )  # fmt: skip
    assert views._team_extras(detail, list("abcde")) == " • Avg Platinum 1 • Party 3+2"
    five = rules.MatchDetail({}, {}, {}, {}, {}, dict.fromkeys("abcde", "p"))
    assert views._team_extras(five, list("abcde")) == " • 5-stack"
    assert views._team_extras(rules.MatchDetail({}, {}, {}), ["a"]) == ""


async def test_a_placement_games_result_comes_from_its_saved_game(games_repo):
    from butterbot.features.valorant.service import ValorantService

    await report_for(games_repo, [played("a", 1, "Bind", "Jett", won=False)])
    svc = ValorantService(None, None, games_repo)
    placement = {"match_id": "a", "tier": {"id": 0, "name": "Unrated"}}
    unknown = {**placement, "match_id": "zz"}  # never saved
    rows = await svc._placement_results([placement, unknown], "me")
    assert rules.history_result(rows[0]) == "loss"
    assert rules.history_result(rows[1]) is None
    assert "result" not in placement  # the cached row is left alone


def _code_lines(text: str) -> list[str]:
    """Every line inside a code block, without its colour codes, and every
    icon row's box (embeds.icon_rows)."""
    blocks = re.findall(r"```(?:ansi)?\n(.*?)```", text, re.S)
    lines = [re.sub(r"\x1b\[\d+m", "", line) for b in blocks for line in b.splitlines()]
    return lines + ICON_ROW.findall(text)


async def test_every_table_fits_a_thread(games_repo):
    # Discord wraps a code line wider than the panel, which breaks the columns.
    view = views.StatsScreen(await report_for(games_repo), owner_id=1)
    screens = []
    for tab in ("overview", "playstyle", "maps", "agents", "weapons", "matches"):
        view.tab, view.picked = tab, None
        view.redraw()
        screens.append(layout_text(view))
    for tab, key in (("maps", "Ascent"), ("agents", "Jett")):
        view.tab, view.picked = tab, key
        view.redraw()
        screens.append(layout_text(view))
    screens += [layout_text(card) for card in view.board]
    lines = [line for text in screens for line in _code_lines(text)]
    assert lines  # the tables were found
    too_wide = [line for line in lines if len(line) > embeds.TABLE_WIDTH]
    assert not too_wide


async def test_no_table_shares_a_row_with_the_picture(games_repo):
    # A section's text sits beside its picture, so a table there gets about
    # two thirds of the width and wraps on a phone.
    view = views.StatsScreen(await report_for(games_repo), owner_id=1)
    tabs = [(t, None) for t in (*views.TAB_KEY, "matches")] + [("maps", "Ascent")]
    for tab, key in tabs:
        view.tab, view.picked = tab, key
        view.redraw()
        for item in view.walk_children():
            if isinstance(item, discord.ui.Section):
                assert not layout.is_table(layout_text([item])), tab


# ---------------- Someone else's click ----------------


async def test_someone_elses_click_opens_their_own_copy_on_that_tab(games_repo):
    from butterbot.core.views import COPY_TIMEOUT

    view = views.StatsScreen(await report_for(games_repo), owner_id=1)
    view.redraw()
    await press_as(view, "Maps", i := FakeInteraction(FakeUser(2)))
    [copy] = i.sent
    mine = copy["view"]
    assert copy["ephemeral"] and mine.owner_id == 2 and mine.timeout == COPY_TIMEOUT
    assert mine.tab == "maps" and view.tab == "overview"  # the owner's is unchanged
    assert not i.edits
    await press_as(mine, "Agents", own := FakeInteraction(FakeUser(2)))
    assert mine.tab == "agents" and own.edits  # theirs: it just changes


async def test_no_copy_while_the_stats_are_loading(games_repo):
    view = views.StatsScreen(await report_for(games_repo), owner_id=1, loading=True)
    view.redraw()
    await press_as(view, "Maps", i := FakeInteraction(FakeUser(2)))
    [refusal] = i.sent
    assert refusal["ephemeral"] and "still loading" in refusal["embed"].description


async def test_someone_elses_map_pick_opens_that_map_in_their_copy(games_repo):
    view = views.StatsScreen(await report_for(games_repo), owner_id=1)
    view.tab = "maps"
    view.redraw()
    [menu] = [c for c in controls(view) if isinstance(c, discord.ui.Select)]
    other = FakeInteraction(FakeUser(2), values=["Bind"])
    other.data["custom_id"] = menu.custom_id
    assert not await view.interaction_check(other)
    mine = other.sent[0]["view"]
    assert (mine.tab, mine.picked) == ("maps", "Bind") and view.picked is None
