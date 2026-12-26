"""/valorant matchup: a lineup's records from saved games, read in the
background, and the panel that picks the lineup with menus."""

import threading

import discord
import pytest

from butterbot.features.riot.rules import Link
from butterbot.features.valorant import matchup as matchup_module
from butterbot.features.valorant.cog import Valorant
from butterbot.features.valorant.matchup import MatchupService
from butterbot.features.valorant.matchup_views import MatchupPanel, record_text
from butterbot.features.valorant.repository import GameRepository, PlayerRepository
from butterbot.features.valorant.rules import matchup
from butterbot.features.valorant.rules.matchup import Played, Record
from tests.fakes import FakeBot, FakeInteraction, FakeUser, items, layout_text, press


def game(n, map_name="Ascent", red=13, blue=5, me="Jett", chad="Omen", with_chad=True,
         mode="Competitive"):  # fmt: skip
    """A saved game: me (and chad, when with_chad) on Red; dan, a stranger,
    on Blue."""
    players = [
        {"puuid": "me", "name": "butter", "tag": "pop", "team": "Red", "agent": me},
        {"puuid": "dan", "name": "dan", "tag": "x", "team": "Blue", "agent": "Sage"},
    ]
    if with_chad:
        players.append(
            {
                "puuid": "chad",
                "name": "chad",
                "tag": "na1",
                "team": "Red",
                "agent": chad,
            }
        )
    return {
        "id": f"g{n}", "started_at": f"2026-12-{10 + n:02}T20:00:00.000Z",
        "season": "e10a6", "map": map_name, "mode": mode,
        "rounds": {"red": red, "blue": blue}, "players": players,
    }  # fmt: skip


TRACKED = {"me": "me", "chad": "chad"}


def test_a_game_from_each_tracked_players_side():
    entries = dict(matchup.played_in(game(1), TRACKED))
    assert set(entries) == {"me", "chad"}  # dan isn't tracked
    me = entries["me"]
    assert (me.map, me.agent, me.won, me.mates) == ("Ascent", "Jett", True, ("chad",))
    assert dict(matchup.played_in(game(2, red=12, blue=12), TRACKED))["me"].won is None
    assert matchup.played_in(game(3, mode="Deathmatch"), TRACKED) == []


def played(*games) -> dict[str, list[Played]]:
    return matchup.by_player([matchup.played_in(g, TRACKED) for g in games])


def test_the_report_counts_map_agent_and_together():
    games = [game(i, "Ascent", me="Jett") for i in range(6)]  # 6-0 Jett on Ascent
    games += [game(10 + i, "Ascent", red=5, blue=13, me="Raze") for i in range(2)]
    games += [game(20 + i, "Bind", red=5, blue=13, with_chad=False) for i in range(5)]
    r = matchup.report(["me", "chad"], played(*games), "Ascent", {"me": "Raze"})
    me, chad = r.players
    assert me.overall == Record(6, 7) and me.on_map == Record(6, 2)
    assert me.on_agent == Record(0, 2) and me.agent_on_map.few
    assert me.best_here == ("Jett", Record(6, 0))  # a better pick here
    assert chad.overall == Record(6, 2) and chad.on_agent is None
    assert r.together == [("chad", Record(6, 2))]
    assert r.all_together is None  # only for 3+
    assert r.best_map is None  # one map together: nothing to compare
    alone = matchup.report(["me"], played(*games), "Bind")
    assert alone.best_map == ("Ascent", Record(6, 2)) and alone.worst_map[0] == "Bind"
    # nothing picked: no best agent or best map lines
    bare = matchup.report(["me"], played(*games))
    assert bare.best_map is None and bare.players[0].best_here is None
    no_agent = matchup.report(["me"], played(*games), "Ascent")
    assert no_agent.players[0].best_here is None


def test_the_estimate_uses_each_players_closest_record():
    lines = matchup.PlayerLines
    six_oh, one_oh = Record(6, 0), Record(1, 0)
    # this agent on this map, when it has enough games
    assert matchup.player_rate(lines("a", Record(1, 9), Record(1, 9), "Jett", Record(1, 9),
                                     Record(1, 9), six_oh)) == six_oh.shrunk  # fmt: skip
    # else the map and agent records, else overall
    both = matchup.player_rate(
        lines("a", Record(), Record(), "Jett", six_oh, Record(0, 6), one_oh)
    )
    assert both == pytest.approx((six_oh.shrunk + Record(0, 6).shrunk) / 2)
    assert (
        matchup.player_rate(lines("a", Record(2, 0), Record(2, 0)))
        == Record(2, 0).shrunk
    )
    assert matchup.player_rate(lines("a", Record(), Record())) is None
    assert Record(2, 0).shrunk == pytest.approx(7 / 12)  # 2-0 says ~58%, not 100%
    strong = lines("a", Record(400, 0), Record(400, 0))
    assert matchup.estimate([strong]) == 75  # never past ESTIMATE_RANGE
    assert matchup.estimate([lines("a", Record(), Record())]) is None


def test_records_read_naturally():
    assert record_text(Record(14, 6)) == "**14W-6L** 70%"
    assert record_text(Record(2, 1)) == "**2W-1L** 67% (few games)"
    assert record_text(Record()) == "no games"


@pytest.fixture
async def saved(db):
    players, games = PlayerRepository(db), GameRepository(db)
    await players.save("butter", "pop", "Gold 1", 10, "me")
    await players.save("chad", "na1", "Gold 2", 20, "chad")
    await games.save_games([game(i) for i in range(3)])
    return players, games


async def test_games_are_read_off_the_loop_and_only_once(saved, monkeypatch):
    players, games = saved
    service = MatchupService(players, games)
    threads, real = [], matchup_module._read

    def read(*args):
        threads.append(threading.current_thread())
        return real(*args)

    monkeypatch.setattr(matchup_module, "_read", read)
    assert len((await service.read())["me"]) == 3
    assert threads and threading.main_thread() not in threads
    await service.read()
    assert len(threads) == 1  # nothing new: nothing read again
    await games.save_games([game(5)])
    assert len((await service.read())["me"]) == 4 and len(threads) == 2
    await players.save("dan", "x", "Iron 1", 0, "dan")  # a new player's old games
    assert len((await service.read())["dan"]) == 4


async def test_what_was_read_is_kept_over_a_restart(saved, monkeypatch):
    import json

    players, games = saved
    first = MatchupService(players, games)
    before = await first.read()
    kept = json.loads(json.dumps(first.data()))  # as cache.keep writes it
    again = MatchupService(players, games)
    assert again.load(kept) == 3
    monkeypatch.setattr(matchup_module, "_read", lambda *a: pytest.fail("read again"))
    assert await again.read() == before  # nothing read from the database again
    assert MatchupService(players, games).load({"format": 0}) == 0  # old shape


@pytest.fixture
async def cog(db, saved):
    cog = Valorant(FakeBot(db))
    await cog.bot.riot_links.save(Link(1, "butter", "pop", "me", "na"))
    return cog


async def open_panel(cog) -> MatchupPanel:
    await cog.matchup.callback(cog, i := FakeInteraction(FakeUser(1)))
    assert i.deferred
    return i.followups[0]["view"]


def menu(panel, placeholder) -> discord.ui.Select:
    return next(
        c for c in items(panel)
        if isinstance(c, discord.ui.Select) and c.placeholder.startswith(placeholder)
    )  # fmt: skip


async def choose(panel, placeholder, *values):
    chosen = menu(panel, placeholder)
    await chosen.callback(click := FakeInteraction(FakeUser(1), values=list(values)))
    return click


async def test_the_panel_picks_a_lineup_with_menus(cog):
    panel = await open_panel(cog)
    text = layout_text(panel)
    assert "**Players** nobody yet" in text  # not the linked account
    assert "The estimate is rough" in text
    show = next(c for c in items(panel) if getattr(c, "label", "") == "Show report")
    assert show.disabled  # nobody picked yet
    options = menu(panel, "Players").options
    assert [o.label for o in options] == ["butter#pop", "chad#na1"]
    assert options[0].description == "3 saved games"
    await choose(panel, "Players", "chad", "me")
    assert "**Players** chad#na1, butter#pop" in layout_text(panel)
    await choose(panel, "Map", "Ascent")
    await choose(panel, "butter#pop's agent", "Jett")
    await press(panel, "Show report", FakeInteraction(FakeUser(1)))
    text = layout_text(panel)
    assert "🗺️ Matchup • Ascent" in text
    assert "chad#na1 with butter#pop: **3W-0L** 100%" in text  # whose record
    assert "Jett: **3W-0L**" in text
    assert "Win chance: **62%**" in text  # 3-0 each, pulled toward 50%
    assert "Right on past games: **51%**" in text
    assert "butter#pop: 62% (all games)" in text  # few games here: overall
    await press(panel, "Edit", FakeInteraction(FakeUser(1)))
    assert "Show report" in [getattr(c, "label", "") for c in items(panel)]
    await press(panel, "Clear", FakeInteraction(FakeUser(1)))
    assert panel.team == [] and panel.map is None and panel.agents == {}


def test_players_past_25_go_in_a_second_menu():
    names = {f"p{i:02}": (f"p{i:02}", "x") for i in range(30)}
    played = {p: [Played("t", "Ascent", "Jett", True, ())] * (40 - i)
              for i, p in enumerate(names)}  # fmt: skip
    panel = MatchupPanel(1, played, names)
    assert [len(p) for p in panel.player_pages] == [25, 5]
    assert panel.player_pages[0][0] == "p00"  # most saved games first
    assert "Players (26-30), most saved games first" in [
        c.placeholder for c in items(panel) if isinstance(c, discord.ui.Select)
    ]


async def test_only_the_opener_can_use_the_panel(cog):
    panel = await open_panel(cog)
    assert not await panel.interaction_check(FakeInteraction(FakeUser(2)))


async def test_no_saved_games_at_all_is_told_how_to_start(db):
    cog = Valorant(FakeBot(db))
    await cog.matchup.callback(cog, i := FakeInteraction(FakeUser(3)))
    sent = (i.followups or i.sent)[0]
    assert sent["ephemeral"] and "/valorant stats" in sent["embed"].description


def test_five_agent_menus_stay_under_discords_emoji_limit(monkeypatch):
    from butterbot.features.valorant import matchup_views

    monkeypatch.setattr(matchup_views.icons, "agent", lambda a: f"<:a_{a}:{len(a)}1>")
    agents = [f"Agent{i:02}" for i in range(30)]
    names = {f"p{i}": (f"p{i}", "x") for i in range(5)}
    played = {p: [Played("t", "Ascent", a, True, ()) for a in agents] for p in names}
    panel = MatchupPanel(1, played, names)
    panel.team, panel.agents = list(names), {"p0": "Agent23"}  # a rarely played pick
    panel.redraw()
    options = [
        o for c in items(panel) if isinstance(c, discord.ui.Select) for o in c.options
    ]
    assert sum(o.emoji is not None for o in options) <= matchup_views.EMOJI_BUDGET
    picked = next(o for o in options if o.value == "Agent23" and o.default)
    assert picked.emoji is not None  # the chosen agent keeps its face
    alone = MatchupPanel(1, played, names)
    alone.team = ["p0"]
    alone.redraw()
    menu_ = next(
        c for c in items(alone) if getattr(c, "placeholder", "") == "p0#x's agent"
    )
    assert all(o.emoji for o in menu_.options[1:])  # one player: every face
