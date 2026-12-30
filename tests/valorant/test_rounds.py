"""Rounds, sides, guns, KAST and clutches saved with each game, and the
background job that downloads old saved games again to add them."""

import json

import pytest

from butterbot.features.valorant import breakdowns, rounds, rules
from butterbot.features.valorant.api import ApiUnavailable, PlayerNotFound, RateLimited
from butterbot.features.valorant.repository import GameRepository, PlayerRepository
from butterbot.features.valorant.service import ValorantService
from tests.valorant.test_live_sync import v4

RED, BLUE = ("me", "mate"), ("you", "foe", "third")


def kill(rnd, at, killer, victim, gun="Vandal", kind="Weapon", assists=()):
    return {
        "round": rnd, "time_in_round_in_ms": at,
        "killer": {"puuid": killer}, "victim": {"puuid": victim},
        "assistants": [{"puuid": a} for a in assists],
        "weapon": {"name": gun, "type": kind},
    }  # fmt: skip


def rnd(number, winner, role, plant=None, defuse=None, guns=None):
    return {
        "id": number, "winning_team": winner, "winning_team_role": role,
        "plant": {"player": {"puuid": plant}} if plant else None,
        "defuse": {"player": {"puuid": defuse}} if defuse else None,
        "stats": [
            {"player": {"puuid": p}, "economy": {"weapon": {"name": g}}}
            for p, g in (guns or {}).items()
        ],
    }  # fmt: skip


def game(round_list, kills):
    players = [{"puuid": p, "team_id": "Red"} for p in RED]
    players += [{"puuid": p, "team_id": "Blue"} for p in BLUE]
    return {"players": players, "rounds": round_list, "kills": kills}


def extras(round_list, kills=()):
    return rounds.player_extras(game(round_list, list(kills)))


def test_sides_and_pistol_rounds():
    x = extras([
        rnd(0, "Red", "Attacker"),    # pistol: Red attacks first
        rnd(1, "Blue", "Defender"),
        rnd(12, "Red", "Defender"),  # pistol: sides swap
        rnd(13, "Blue", "Attacker"),
    ])  # fmt: skip
    assert (x["me"]["atk"], x["me"]["def"], x["me"]["pistol"]) == (
        [1, 2], [1, 2], [2, 2],
    )  # fmt: skip
    assert (x["you"]["atk"], x["you"]["def"], x["you"]["pistol"]) == (
        [1, 2], [1, 2], [0, 2],
    )  # fmt: skip


def test_guns_count_kills_and_rounds_bought():
    x = extras(
        [
            rnd(0, "Red", "Attacker", guns={"me": "Vandal", "mate": "Ghost"}),
            rnd(1, "Blue", "Defender", guns={"me": "Vandal"}),
        ],
        [
            kill(0, 100, "me", "you"),
            kill(0, 200, "me", "foe", gun="Melee"),
            kill(0, 300, "mate", "third", gun="Shock Bolt", kind="Ability"),
            kill(1, 100, "me", "mate"),  # a teammate: not a kill
            kill(1, 40000, None, "me", gun="Spike", kind="Bomb"),
        ],
    )
    assert x["me"]["guns"] == {"Vandal": [1, 2, 1], "Melee": [1, 0, 0]}
    assert x["mate"]["guns"] == {"Ghost": [0, 1, 1], rounds.ABILITIES: [1, 0, 0]}


def test_kast_counts_kills_assists_survival_and_trades():
    x = extras(
        [rnd(0, "Red", "Attacker")],
        [
            kill(0, 1000, "foe", "mate"),
            kill(0, 2500, "me", "foe", assists=["mate"]),  # trades mate
            kill(0, 9000, "you", "me"),  # nobody trades me in time
            kill(0, 15000, "third", "you"),  # a teammate: no trade for me
        ],
    )
    kast = {p: x[p]["kast"] for p in RED + BLUE}
    # me: a kill. mate: traded (and an assist). foe: a kill. you: a kill.
    # third: survived.
    assert kast == {"me": 1, "mate": 1, "you": 1, "foe": 1, "third": 1}
    y = extras([rnd(0, "Blue", "Defender")], [kill(0, 100, "you", "me")])
    assert y["me"]["kast"] == 0  # died, no kill, assist or trade


def test_late_trades_dont_count():
    x = extras(
        [rnd(0, "Red", "Attacker")],
        [
            kill(0, 1000, "foe", "mate"),
            kill(0, 1000 + rounds.TRADE_MS + 1, "me", "foe"),
        ],
    )
    assert x["mate"]["kast"] == 0


def test_multikills_and_first_blood_rounds_won():
    x = extras(
        [rnd(0, "Red", "Attacker"), rnd(1, "Blue", "Defender")],
        [
            kill(0, 100, "me", "you"), kill(0, 200, "me", "foe"),
            kill(0, 300, "me", "third"),
            kill(1, 100, "me", "you"), kill(1, 900, "foe", "me"),
        ],
    )  # fmt: skip
    assert x["me"]["multi"] == {"3": 1}
    assert x["me"]["fb_won"] == 1  # first blood in both, won only round 0


def test_clutches_from_the_kill_order():
    x = extras(
        [rnd(0, "Red", "Attacker"), rnd(1, "Blue", "Defender")],
        [
            # Round 0: mate dies, me alone against 3 and wins.
            kill(0, 100, "you", "mate"), kill(0, 200, "me", "you"),
            kill(0, 300, "me", "foe"), kill(0, 400, "me", "third"),
            # Round 1: me alone again and loses; the spike kill doesn't count.
            kill(1, 100, "you", "mate"), kill(1, 200, "foe", "me"),
            kill(1, 40000, None, "third", gun="Spike", kind="Bomb"),
        ],
    )  # fmt: skip
    assert x["me"]["clutch"] == [1, 2]
    assert x["third"]["clutch"] == [0, 0]  # the 1v1 was my clutch, not theirs
    assert x["you"]["clutch"] == [0, 0]


def test_plants_and_defuses():
    x = extras([rnd(0, "Red", "Attacker", plant="me"), rnd(1, "Blue", "Defender",
                                                         plant="mate", defuse="foe")])  # fmt: skip
    assert (x["me"]["plants"], x["mate"]["plants"], x["foe"]["defuses"]) == (1, 1, 1)


def test_saved_games_carry_extras_and_old_ones_dont():
    raw = v4("a", 1)
    raw["rounds"] = [rnd(0, "Red", "Attacker")]
    raw["players"][0]["party_id"] = "party1"
    game_ = rules.compact_game(raw)
    assert rounds.has_extras(game_) and game_["players"][0]["party"] == "party1"
    record = rules.record_for(game_, "me")
    assert record["stats"]["extras"]["atk"] == [1, 1]
    old = {k: v for k, v in game_.items() if k != "v"}
    assert rules.record_for(old, "me")["stats"]["extras"] is None


def test_period_totals_add_up_the_games_that_have_extras():
    def played(atk_won, kast):
        raw = v4("a", 1)
        # "me" is Red and attacks: Red wins attacking, or Blue wins defending.
        won = ("Red", "Attacker") if atk_won else ("Blue", "Defender")
        raw["rounds"] = [rnd(0, *won)]
        game_ = rules.compact_game(raw)
        record = rules.record_for(game_, "me")
        record["stats"]["extras"]["kast"] = kast
        return record

    old = rules.record_for(old_game("o", 3), "me")
    t = rules.totals([played(True, 10), played(False, 8), old])
    assert (t.matches, t.extras_games, t.extras_rounds) == (3, 2, 36)
    assert t.extras["atk"] == [1, 2] and t.rate("atk") == 50
    assert t.rate("def") is None
    assert t.kast == pytest.approx(18 / 36 * 100)
    assert rules.totals([old]).kast is None


def test_merge_adds_lists_dicts_and_numbers():
    total = rounds.merge({}, {"atk": [1, 2], "multi": {"3": 1}, "kast": 5})
    rounds.merge(total, {"atk": [0, 1], "multi": {"3": 1, "4": 1}, "kast": 2})
    assert total == {"atk": [1, 3], "multi": {"3": 2, "4": 1}, "kast": 7}


# ---------------- Downloading old games again ----------------


@pytest.fixture
def games_repo(db):
    return GameRepository(db)


def full(match_id, hours_ago):
    """A v4 game with round data, as HenrikDev sends it."""
    raw = v4(match_id, hours_ago)
    raw["rounds"] = [rnd(0, "Red", "Attacker")]
    return raw


def old_game(match_id, hours_ago):
    """Saved before round data was kept."""
    return rules.compact_game(v4(match_id, hours_ago))


class Refetch:
    def __init__(self, answers):
        self.answers = answers  # match id -> raw game or an exception
        self.asked = []

    async def game(self, match_id, region, priority):
        self.asked.append((match_id, region, priority))
        answer = self.answers[match_id]
        if isinstance(answer, Exception):
            raise answer
        return answer


async def test_old_games_are_downloaded_again_newest_first(games_repo):
    await games_repo.save_games([old_game("a", 1), old_game("b", 2), old_game("c", 3)])
    api = Refetch({"a": full("a", 1), "b": PlayerNotFound(), "c": full("c", 3)})
    service = ValorantService(api, None, games_repo)

    first = await service.refetch_old_games(batch=2)
    assert (first.saved, first.failed, first.left) == (1, 1, True)
    assert (first.waiting, first.total) == (1, 3)  # only c is left
    assert [a[0] for a in api.asked] == ["a", "b"]
    assert all(priority == 1 for _, _, priority in api.asked)  # LATER

    second = await service.refetch_old_games(batch=2)
    assert (second.saved, second.failed, second.left) == (1, 0, False)
    assert (second.waiting, second.total) == (0, 3)
    assert await games_repo.outdated(10) == []  # b failed: not asked again
    saved = await games_repo.games(["a", "b"])
    assert rounds.has_extras(saved["a"]) and not rounds.has_extras(saved["b"])
    assert json.dumps(saved["b"]).count("refetch_failed") == 1


async def test_refetch_stops_when_rate_limited(games_repo):
    await games_repo.save_games([old_game("a", 1), old_game("b", 2)])
    api = Refetch({"a": RateLimited(30), "b": PlayerNotFound()})
    result = await ValorantService(api, None, games_repo).refetch_old_games()
    assert result.rate_limited and result.left and result.saved == 0
    assert await games_repo.outdated(10) == ["a", "b"]  # nothing marked


async def test_refetch_waits_out_an_outage_instead_of_giving_up(games_repo):
    await games_repo.save_games([old_game("a", 1)])
    api = Refetch({"a": ApiUnavailable()})
    result = await ValorantService(api, None, games_repo).refetch_old_games()
    assert result.left and not result.rate_limited and result.failed == 0
    assert await games_repo.outdated(10) == ["a"]  # tried again next run


async def test_a_game_that_comes_back_without_rounds_isnt_asked_for_again(
    games_repo,
):
    await games_repo.save_games([old_game("a", 1)])
    api = Refetch({"a": v4("a", 1)})  # no round data again
    result = await ValorantService(api, None, games_repo).refetch_old_games()
    assert result.failed == 1 and await games_repo.outdated(10) == []


def test_games_without_round_data_are_saved_without_extras():
    game_ = rules.compact_game(v4("a", 1))  # the v4 fixture has no rounds
    assert not rounds.has_extras(game_)
    assert rules.record_for(game_, "me")["stats"]["extras"] is None


def test_first_blood_round_won_uses_the_saved_first_blood():
    x = extras(
        [rnd(0, "Red", "Attacker")],
        [{**kill(0, 0, "you", "mate"), "time_in_round_in_ms": None},  # no time
         kill(0, 500, "me", "you")],
    )  # fmt: skip
    assert x["me"]["fb_won"] == 1


async def test_refetch_with_nothing_left(games_repo):
    await games_repo.save_games([rules.compact_game(full("new", 1))])
    result = await ValorantService(Refetch({}), None, games_repo).refetch_old_games()
    assert (result.saved, result.left) == (0, False)


# ---------------- The round log (game version 3) ----------------


def test_the_round_log_keeps_each_rounds_plant_economy_and_kills():
    raw = v4("a", 1, also=("mate",))  # players: me, you, mate
    first = rnd(0, "Red", "Attacker")
    first["plant"] = {"round_time_in_ms": 40000, "site": "B",
                      "player": {"puuid": "mate"}}  # fmt: skip
    first["defuse"] = None
    first["result"] = "Detonate"
    first["stats"] = [{"player": {"puuid": "me"}, "economy": {
        "loadout_value": 3900, "remaining": 200,
        "weapon": {"name": "Vandal"}, "armor": {"name": "Heavy Armor"}}}]  # fmt: skip
    raw["rounds"] = [first]
    raw["kills"] = [
        kill(0, 9000, "you", "me", gun="Sheriff"),
        kill(0, 2000, "me", "you", assists=("mate",)),
        kill(0, 50000, "you", "mate", gun="Spike", kind="Bomb"),
    ]
    [log] = rules.compact_game(raw)["r"]
    assert (log["w"], log["s"], log["res"]) == ("red", "atk", "Detonate")
    assert log["pl"] == [40000, "B", 2] and log["df"] is None
    assert log["e"] == [[3900, 200, "Vandal", "Heavy Armor"], None, None]
    assert log["k"] == [  # in order, players by their place in the game
        [2000, 0, 1, "Vandal", [2]],
        [9000, 1, 0, "Sheriff", []],
        [50000, 1, 2, "Bomb", []],
    ]


async def test_the_round_log_is_saved_apart_from_the_game(games_repo):
    raw = v4("a", 1)
    raw["rounds"] = [rnd(0, "Red", "Attacker")]
    game_ = rules.compact_game(raw)
    assert rounds.is_current(game_)
    await games_repo.save_games([game_])
    saved = (await games_repo.games(["a"]))["a"]
    assert "r" not in saved and rounds.has_extras(saved)
    game_text, log_text = (await games_repo.raw_games(["a"]))["a"]
    assert json.loads(log_text) == game_["r"] and "r" not in json.loads(game_text)


async def test_games_saved_before_the_round_log_are_downloaded_again(games_repo):
    raw = v4("a", 1)
    raw["rounds"] = [rnd(0, "Red", "Attacker")]
    v2 = rules.compact_game(raw)
    v2["v"] = rounds.EXTRAS_VERSION
    del v2["r"]
    await games_repo.save_games([v2])
    assert rounds.has_extras(v2) and not rounds.is_current(v2)
    assert await games_repo.outdated(10) == ["a"]
    service = ValorantService(Refetch({"a": raw}), None, games_repo)
    assert (await service.refetch_old_games()).saved == 1
    assert await games_repo.outdated(10) == []
    assert json.loads((await games_repo.raw_games(["a"]))["a"][1])[0]["w"] == "red"


# ---------------- Stats from the round log ----------------

PLAYERS = [{"puuid": p, "team": "Red"} for p in RED] + [
    {"puuid": p, "team": "Blue"} for p in BLUE
]  # me 0, mate 1 (Red); you 2, foe 3, third 4 (Blue)


def logged(w="red", kills=(), plant=None, economy=None):
    return {"w": w, "s": "atk", "res": "Elimination", "pl": plant, "df": None,
            "e": economy or [None] * 5, "k": [list(k) for k in kills]}  # fmt: skip


def test_rounds_lost_after_dying_first():
    log = [
        logged("blue", [(1000, 2, 0, "Vandal", [])]),  # died first, lost
        logged("red", [(1000, 2, 0, "Vandal", [])]),  # died first, won
        logged("red", [(1000, 0, 2, "Vandal", [])]),  # got the first kill
        logged("blue", [(500, 2, 0, "Bomb", []), (900, 3, 1, "Vandal", [])]),
    ]  # the spike doesn't count as a first death
    assert rounds.log_stats(log, PLAYERS, "me")["fd"] == [1, 2]


def test_trades_both_ways():
    log = [logged(kills=[
        (1000, 2, 0, "Vandal", []),    # you kill me...
        (4000, 1, 2, "Vandal", []),    # ...mate kills you 3 s later: traded
        (10000, 3, 1, "Vandal", []),   # foe kills mate...
        (12000, 4, 1, "Vandal", []),   # (a second kill can't trade twice)
        (13000, 0, 3, "Vandal", []),   # mine, but foe killed mate 3 s before
    ]), logged(kills=[
        (1000, 3, 0, "Vandal", []),    # foe kills me; nobody trades in time
        (9000, 1, 3, "Vandal", []),
    ]), logged(kills=[
        (1000, 2, 1, "Vandal", []),    # you kill mate...
        (3000, 0, 2, "Vandal", []),    # ...I kill you: a trade kill
        (20000, 0, 3, "Vandal", []),   # too late after anything: not a trade
    ])]  # fmt: skip
    stats = rounds.log_stats(log, PLAYERS, "me")
    assert stats["trade"] == [1, 2] and stats["tk"] == 2 and stats["kills"] == 3
    t = rules.Totals(log=stats, log_games=1)
    assert breakdowns.trades_line(t) == (
        "Teammates traded your death **1** times (**50%**)\n"
        "You traded a teammate's death **2** times (**67%** of your kills)"
    )


def test_buys_by_the_teams_average_loadout():
    def eco(red_value):
        return [[red_value, 0, "Vandal", None]] * 2 + [[4000, 0, "Vandal", None]] * 3

    log = [logged(economy=eco(800))] + [logged(economy=eco(1500))] * 11
    log += [logged(economy=eco(800))]  # round 12: a pistol round again
    log += [logged("blue", economy=eco(3000)), logged(economy=eco(4500))]
    buys = rounds.log_stats(log, PLAYERS, "me")["buy"]
    assert buys == {"pistol": [2, 2], "eco": [11, 11], "force": [0, 1],
                    "full": [1, 1]}  # fmt: skip


def test_spike_sites_and_retakes():
    log = [
        logged("red", plant=[30000, "A", 1]),  # mate planted A, won
        logged("blue", plant=[30000, "A", 0]),  # I planted A, lost
        logged("red", plant=[30000, "B", 3]),  # they planted, we retook
        logged("blue", plant=[30000, "B", 4]),
        logged("red"),  # no plant
    ]
    stats = rounds.log_stats(log, PLAYERS, "me")
    assert stats["site"] == {"A": [1, 2]} and stats["retake"] == [1, 2]


def shot(killer, victim, at=1000, weapon="Vandal"):
    return (at, killer, victim, weapon, [])


def pi_log(before_last: list[tuple], last: list[tuple]) -> list[dict]:
    """Rounds where "me" (0) dies to "you" (2) once each, plus extra kills."""
    return [logged("blue", [shot(2, 0)]) for _ in range(13)] + [
        logged("blue", before_last),
        logged("blue", last),
    ]


def pi(log) -> int:
    return rounds.log_stats(log, PLAYERS, "me")["pi"]


def test_a_pi_game_passes_through_3_kills_14_deaths():
    three_kills = [shot(0, 2, 100), shot(0, 3, 200), shot(0, 4, 300)]
    # 3 kills then the 14th death: 3-14, then two more kills: ends 5-14.
    log = pi_log(three_kills, [shot(2, 0, 400), shot(0, 3, 500), shot(0, 4, 600)])
    assert pi(log) == 1
    # Ending exactly 3-14 counts too.
    assert pi(pi_log(three_kills, [shot(2, 0)])) == 1


def test_going_round_3_14_isnt_a_pi_game():
    # 13 deaths, then 4 kills before the 14th death: 4-14, never 3-14.
    four = [shot(0, 2, 100), shot(0, 3, 200), shot(0, 4, 300), shot(0, 2, 350)]
    assert pi(pi_log(four, [shot(2, 0, 400)])) == 0
    assert pi(pi_log([shot(0, 2)], [shot(2, 0)])) == 0  # 1-14


def test_pi_counts_kills_and_deaths_like_the_scoreboard():
    two = [shot(0, 2, 100), shot(0, 3, 200)]
    # A team kill isn't a kill: still 2 kills at the 14th death.
    assert pi(pi_log([*two, shot(0, 1, 250)], [shot(2, 0, 400)])) == 0
    # The spike isn't a death: 3 kills, and only 13 deaths at the end...
    spiked = [logged("blue", [shot(2, 0, weapon="Bomb")])]
    three = [*two, shot(0, 4, 300)]
    assert pi(pi_log(three, [shot(0, 0, weapon="Bomb")])) == 0
    # ... while dying to your own ability is (the scoreboard counts it).
    assert pi(pi_log(three, [shot(0, 0, weapon="Ability")])) == 1
    assert pi(spiked + pi_log(three, [shot(2, 0)])) == 1  # spike death ignored


def test_kills_are_replayed_in_time_order():
    # The log lists the death first but the 3rd kill happened before it.
    two = [shot(0, 2, 100), shot(0, 3, 200)]
    assert pi(pi_log(two, [shot(2, 0, 900), shot(0, 4, 300)])) == 1


def test_log_stats_reach_the_totals_and_the_pages():
    log = [logged("blue", [(1000, 2, 0, "Vandal", [])], plant=[1, "A", 2])]
    record = {"meta": {"id": "a", "map": {"name": "Ascent"}},
              "stats": {"team": "Red", "log": rounds.log_stats(log, PLAYERS, "me")},
              "teams": {"red": 5, "blue": 13}}  # fmt: skip
    t = rules.totals([record, {**record, "stats": {"team": "Red"}}])
    assert t.log_games == 1 and t.log["fd"] == [1, 1]
    assert breakdowns.first_death_lost(t) == "**100%**"
    assert breakdowns.trades_line(t) == (
        "Teammates traded your death **0** times (**0%**)\n"
        "You traded a teammate's death **0** times"
    )
    assert breakdowns.spike_lines(t).splitlines()[2] == "Retakes   0%       1"
    assert breakdowns.log_note(t) == ("π, trades, buys, spike sites: 1 of 2 games")
    assert breakdowns.log_note(t, all_time=True).endswith(
        "(the rest aren't downloaded in full yet)"
    )


def test_no_log_means_no_new_lines():
    t = rules.Totals(matches=3)
    assert breakdowns.trades_line(t) is None and breakdowns.buys_line(t) is None
    assert breakdowns.spike_lines(t) is None and breakdowns.log_note(t) is None
    assert breakdowns.first_death_lost(t) is None


def test_rounds_with_missing_economy_or_kill_times_dont_break_or_inflate():
    log = [
        {"w": "red", "k": [[None, 2, 0, "Vandal", []], [90000, 1, 2, "Vandal", []]]},
        logged(economy=[[3000, 0, "Spectre", None]]),  # a short economy list
    ]
    stats = rounds.log_stats(log, PLAYERS, "me")
    assert stats["trade"] == [0, 1] and stats["tk"] == 0
    assert stats["buy"] == {"pistol": [1, 1], "force": [1, 1]}  # mate missing


async def test_the_pi_board_counts_each_tracked_player_across_saved_games(
    db, games_repo
):
    three_kills = [shot(0, 2, 100), shot(0, 3, 200), shot(0, 4, 300)]
    pied = pi_log(three_kills, [shot(2, 0)])  # me (0) pied, the others not
    named = [{**p, "name": p["puuid"].title(), "tag": "NA1"} for p in PLAYERS]
    renamed = [{**named[0], "name": "Old Name"}, *named[1:]]

    def game(match_id, players, log):
        return {"id": match_id, "started_at": "2026-12-01T00:00:00Z",
                "season": "e1", "players": players, "r": log}  # fmt: skip

    await games_repo.save_games([
        game("a", named, pied),
        game("b", renamed, pied),  # before a rename: same puuid, still counts
        game("c", named, pi_log([], [])),  # 0-14: never 3-14
        game("d", named, pied),
    ])  # fmt: skip
    players = PlayerRepository(db)
    await players.save("Me", "NA1", "Gold 1", 10)
    await players.save("You", "NA1", "Gold 2", 20)
    board = await ValorantService(None, players, games_repo).pi_board()
    assert [(p["name"], p["count"]) for p in board.rows] == [("Me", 3)]  # nobody else
    assert (board.read, board.known) == (4, 4)


async def test_the_pi_board_counts_listed_games_not_read_yet(db, games_repo):
    named = [{**p, "name": p["puuid"].title(), "tag": "NA1"} for p in PLAYERS]
    await games_repo.save_games([{"id": "a", "started_at": "2026-12-20T00:00:00Z",
                                  "season": "e1", "players": named, "r": []}])  # fmt: skip
    await games_repo.add_history("me", [
        ("a", "2026-12-20T00:00:00Z"),  # saved
        ("b", "2026-12-21T00:00:00Z"),  # on the list, not saved: not read
        ("old", "2026-11-01T00:00:00Z"),  # older ones count too
    ])  # fmt: skip
    await games_repo.add_history("you", [("c", "2026-12-21T00:00:00Z")])  # untracked
    players = PlayerRepository(db)
    await players.save("Me", "NA1", "Gold 1", 10)
    service = ValorantService(None, players, games_repo)
    board = await service.pi_board()
    assert (board.rows, board.read, board.known) == ([], 1, 3)
    assert board.since == "2026-12-20T00:00:00Z"  # the oldest game counted


def test_the_pi_footer_says_when_every_game_is_read():
    from butterbot.features.valorant.service import PiBoard
    from butterbot.features.valorant.views import pi_read

    assert pi_read(PiBoard([], 875, 901)) == "875/901 games read"
    assert pi_read(PiBoard([], 1, 1)) == "All 1 game read"


async def test_the_pi_board_reads_each_saved_game_once(db, games_repo, monkeypatch):
    named = [{**p, "name": p["puuid"].title(), "tag": "NA1"} for p in PLAYERS]
    three_kills = [shot(0, 2, 100), shot(0, 3, 200), shot(0, 4, 300)]
    pied = pi_log(three_kills, [shot(2, 0)])

    def game(match_id):
        return {"id": match_id, "started_at": "2026-12-01T00:00:00Z",
                "season": "e1", "players": named, "r": pied}  # fmt: skip

    players = PlayerRepository(db)
    await players.save("Me", "NA1", "Gold 1", 10)
    service = ValorantService(None, players, games_repo)
    read = []
    real = games_repo.logged_games

    async def logged_games(ids):
        read.append(ids)
        return await real(ids)

    monkeypatch.setattr(games_repo, "logged_games", logged_games)
    await games_repo.save_games([game("a"), game("b")])
    assert [p["count"] for p in (await service.pi_board()).rows] == [2]
    await games_repo.save_games([game("c")])
    board = await service.pi_board()
    assert [(p["count"], p["place"]) for p in board.rows] == [(3, 1)]
    assert read == [["a", "b"], ["c"]]  # only the new game the second time
    assert (await service.pi_board()).read == 3 and len(read) == 2


async def test_games_read_for_games_pied_are_kept_over_a_restart(db, games_repo):
    import json

    named = [{**p, "name": p["puuid"].title(), "tag": "NA1"} for p in PLAYERS]
    pied = pi_log([shot(0, 2, 100), shot(0, 3, 200), shot(0, 4, 300)], [shot(2, 0)])
    players = PlayerRepository(db)
    await players.save("Me", "NA1", "Gold 1", 10)
    await games_repo.save_games(
        [{"id": "a", "started_at": "2026-12-01T00:00:00Z", "season": "e1",
          "players": named, "r": pied}]
    )  # fmt: skip
    before = ValorantService(None, players, games_repo)
    await before.read_pied()  # what a job does after saving games
    kept = json.loads(json.dumps(before.pied_data()))  # through the file

    after = ValorantService(None, players, games_repo)
    assert after.load_pied(kept) == 1
    assert after._pied == before._pied
    read = []

    async def logged_games(ids):
        read.append(ids)
        return []

    games_repo.logged_games = logged_games
    assert [p["count"] for p in (await after.pi_board()).rows] == [1]
    assert read == []  # nothing read again after the restart
    assert after.load_pied({**kept, "score": [4, 14]}) == 0  # another pi score
    assert after.load_pied(None) == 0  # no file


async def test_the_pi_board_also_counts_this_act_alone(db, games_repo):
    named = [{**p, "name": p["puuid"].title(), "tag": "NA1"} for p in PLAYERS]
    three_kills = [shot(0, 2, 100), shot(0, 3, 200), shot(0, 4, 300)]
    pied = pi_log(three_kills, [shot(2, 0)])

    def game(match_id, season, day):
        return {"id": match_id, "started_at": f"2026-12-{day}T00:00:00Z",
                "season": season, "players": named, "r": pied}  # fmt: skip

    await games_repo.save_games(
        [game("a", "e11a5", "01"), game("b", "e11a5", "02"), game("c", "e11a6", "20")]
    )
    players = PlayerRepository(db)
    await players.save("Me", "NA1", "Gold 1", 10)
    board = await ValorantService(None, players, games_repo).pi_board()
    assert [p["count"] for p in board.rows] == [3] and board.read == 3
    assert board.act == "e11a6"  # the newest game's act
    assert [p["count"] for p in board.act_rows] == [1] and board.act_read == 1


def test_pi_counts_keep_each_players_newest_pi_game():
    me = ("me", "me", "na1", True, False)
    ended = ("me", "me", "na1", True, True)  # the game ended 3/14
    missed = ("me", "me", "na1", False, False)
    games = [("2026-12-01T00:00:00Z", (me,)), ("2026-12-20T00:00:00Z", (missed,)),
             ("2026-12-10T00:00:00Z", (ended,))]  # fmt: skip
    counted = rounds.pi_counts(games, {("me", "na1")})
    assert counted.pied == {("me", "na1"): 2}
    assert counted.exact == {("me", "na1"): 1}
    assert counted.last == {("me", "na1"): "2026-12-10T00:00:00Z"}  # not the 20th
    assert counted.first == "2026-12-01T00:00:00Z"  # the oldest game counted


def blaze_log(last: list[tuple]) -> list[dict]:
    """19 deaths for "me" (0), then 4 kills, then `last`."""
    four = [shot(0, 2, 100), shot(0, 3, 200), shot(0, 4, 300), shot(0, 2, 350)]
    return [logged("blue", [shot(2, 0)]) for _ in range(19)] + [
        logged("blue", four),
        logged("blue", last),
    ]


def test_log_stats_count_4_20s_and_goose_eggs():
    ended = [{**PLAYERS[0], "kills": 4, "deaths": 20}, *PLAYERS[1:]]
    stats = rounds.log_stats(blaze_log([shot(2, 0)]), ended, "me")
    assert (stats["blaze"], stats["blaze_end"], stats["zero"]) == (1, 1, 0)
    passed = rounds.log_stats(blaze_log([shot(2, 0), shot(0, 3, 2000)]), PLAYERS, "me")
    assert (passed["blaze"], passed["blaze_end"]) == (1, 0)  # went on to 5/20
    assert rounds.log_stats(blaze_log([]), PLAYERS, "me")["blaze"] == 0  # 4/19
    zero = [{**PLAYERS[0], "kills": 0, "deaths": 10}, *PLAYERS[1:]]
    assert rounds.log_stats([], zero, "me")["zero"] == 1
    # Fewer deaths: they left early, or a surrender cut the game short
    left = [{**PLAYERS[0], "kills": 0, "deaths": 9}, *PLAYERS[1:]]
    assert rounds.log_stats([], left, "me")["zero"] == 0


def test_pi_players_carry_every_score_line():
    named = [{**p, "name": p["puuid"].title(), "tag": "NA1"} for p in PLAYERS]
    game = {"players": [{**named[0], "kills": 4, "deaths": 20}, *named[1:]],
            "fb": {"me": 3}, "fd": {"me": 5, "x": 1}, "rounds": {"red": 7, "blue": 13}}  # fmt: skip
    me = rounds.pi_players(game, blaze_log([shot(2, 0)]))[0]
    # the marks, then first bloods, first deaths and the game's rounds, then
    # the placings (no scores here: nothing to rank)
    assert me == ("me", "me", "na1", False, False, True, True, False, 3, 5, 20,
                  False, False, False, 0, 0, 0)  # fmt: skip


def test_placings_by_combat_score():
    players = [{"score": s} for s in (300, 100, 250, 200, 50, 90)]
    team = ["red", "red", "red", "blue", "blue", "blue"]
    assert rounds.placings(players, team) == [
        (True, False, False),  # the lobby's top score: match MVP
        (False, True, False),  # red's lowest: bottom frag
        (False, False, False),
        (False, False, False),
        (False, True, True),  # blue's lowest and the lobby's: both
        (False, False, False),
    ]
    tied = [{"score": 300}, {"score": 300}, {"score": 10}, {"score": 10}]
    both = rounds.placings(tied, ["red", "blue", "red", "blue"])
    assert both == [(True, False, False)] * 2 + [(False, True, True)] * 2  # shared
    same = rounds.placings([{"score": 0}] * 4, ["red", "red", "blue", "blue"])
    assert same == [(False, False, False)] * 4  # nothing to rank
    alone = rounds.placings([{"score": 5}, {"score": 1}], ["red", "blue"])
    assert alone == [(True, False, False), (False, False, True)]  # no team of one
    level = [{"score": s} for s in (300, 100, 0, 0)]  # blue all 0 (a remake)
    assert [
        b for _, b, _ in rounds.placings(level, ["red", "red", "blue", "blue"])
    ] == [False, True, False, False]  # nobody on an all-equal team is its bottom frag
    teamless = rounds.placings([{"score": 5}, {"score": 1}], ["", ""])
    assert [b for _, b, _ in teamless] == [False, False]


def test_pi_counts_count_any_score_line():
    me = ("me", "me", "na1", False, False, True, False, False)
    ended = ("me", "me", "na1", False, False, True, True, True)
    games = [("2026-12-01T00:00:00Z", (me,)), ("2026-12-02T00:00:00Z", (ended,))]
    blaze = rounds.pi_counts(games, {("me", "na1")}, "blaze")
    assert (blaze.pied, blaze.exact) == ({("me", "na1"): 2}, {("me", "na1"): 1})
    zero = rounds.pi_counts(games, {("me", "na1")}, "zero")
    assert (zero.pied, zero.exact) == ({("me", "na1"): 1}, {})  # no exact 0
    assert rounds.pi_counts(games, {("me", "na1")}).pied == {("me", "na1"): 0}


async def test_the_board_has_4_20s_and_goose_eggs_too(db, games_repo):
    named = [{**p, "name": p["puuid"].title(), "tag": "NA1"} for p in PLAYERS]
    ended = [{**named[0], "kills": 4, "deaths": 20}, *named[1:]]
    zero = [{**named[0], "kills": 0, "deaths": 12}, *named[1:]]

    def game(match_id, season, players, log):
        return {"id": match_id, "started_at": "2026-12-01T00:00:00Z",
                "season": season, "players": players, "r": log}  # fmt: skip

    await games_repo.save_games([
        game("a", "e11a5", ended, blaze_log([shot(2, 0)])),
        game("b", "e11a6", zero, []),
    ])  # fmt: skip
    players = PlayerRepository(db)
    await players.save("Me", "NA1", "Gold 1", 10)
    board = await ValorantService(None, players, games_repo).pi_board()
    assert [(p["count"], p["exact"]) for p in board.ranked("blaze", False)] == [(1, 1)]
    assert board.ranked("blaze", True) == []  # not this act
    assert [p["count"] for p in board.ranked("zero", True)] == [1]
    assert board.ranked("pi", False) == board.rows == []


async def test_stats_read_saved_games_a_few_at_a_time(games_repo, monkeypatch):
    from butterbot.features.valorant import service as service_module

    monkeypatch.setattr(service_module, "READ_CHUNK", 2)
    games = [rules.compact_game(v4(f"g{i}", 10 + i)) for i in range(5)]
    games[1].pop("r", None)  # one saved without a round log
    await games_repo.save_games(games)
    service = ValorantService(None, None, games_repo)
    ids = ["g0", "g1", "g2", "g3", "g4", "stored-only"]
    stored = {"stored-only": {"meta": {"id": "stored-only"}}}
    records, newest, detailed = await service._records(ids, "me", stored)
    assert [r["meta"]["id"] for r in records] == ids  # in order, none lost
    assert newest["id"] == "g0" and detailed == 5
    assert records[1]["stats"]["log"] is None  # no round log: no log stats


async def test_the_pi_board_is_counted_again_only_after_a_change(
    db, games_repo, monkeypatch
):
    from butterbot.features.valorant import service as service_module

    named = [{**p, "name": p["puuid"].title(), "tag": "NA1"} for p in PLAYERS]
    pied = pi_log([shot(0, 2, 100), shot(0, 3, 200), shot(0, 4, 300)], [shot(2, 0)])

    def game(match_id):
        return {"id": match_id, "started_at": "2026-12-01T00:00:00Z",
                "season": "e1", "players": named, "r": pied}  # fmt: skip

    counts = []
    real = service_module._pi_boards

    def counting(*args):
        counts.append(1)
        return real(*args)

    monkeypatch.setattr(service_module, "_pi_boards", counting)
    players = PlayerRepository(db)
    await players.save("Me", "NA1", "Gold 1", 10)
    await games_repo.save_games([game("a")])
    service = ValorantService(None, players, games_repo)
    await service.read_pied()  # what a job does: counted in the background
    board = await service.pi_board()  # a click: nothing to count
    assert len(counts) == 1 and board.rows[0]["count"] == 1
    await players.save("Me", "NA1", "Gold 3", 50)  # a new rank: no recount
    board = await service.pi_board()
    assert len(counts) == 1 and board.rows[0]["rank"] == "Gold 3"
    await games_repo.save_games([game("b")])  # a new game: counted again
    assert (await service.pi_board()).rows[0]["count"] == 2 and len(counts) == 2
    await players.save("You", "NA1", "Gold 2", 20)  # a new player too
    await service.pi_board()
    assert len(counts) == 3


def test_share_counts_add_up_openers_and_placings():
    marks = (False,) * 5
    me = ("me", "me", "na1", *marks, 3, 1, 20, True, False, False, 10, 30, 5)
    renamed = ("me", "new", "na1", *marks, 1, 4, 25, False, True, True, 2, 20, 3)
    other = ("x", "x", "na1", *marks, 9, 9, 20, True, False, False, 50, 1, 0)
    old = ("me", "me", "na1", *marks, 1, 1, 20)  # an older shape: not counted
    games = [("t1", (me, other)), ("t2", (renamed,)), ("t3", (old,))]
    counted = rounds.share_counts(games, {("me", "na1")})
    assert counted == {
        ("me", "na1"): rounds.Shares(games=2, rounds=45, fb=4, fd=5, mvp=1,
                                     bottom=1, last=1, head=12, body=50, leg=8)
    }  # fmt: skip
    assert counted[("me", "na1")].shots == 70


def test_share_boards_rank_by_share_with_enough_games():
    from butterbot.features.valorant import service as svc

    def game(fb_a, fb_b, fb_c):
        none, mvp = (False, False, False), (True, False, False)
        return ("t", (("a", "a", "na1", *[False] * 5, fb_a, 0, 20, *none, 5, 10, 5),
                      ("b", "b", "na1", *[False] * 5, fb_b, 0, 20, *none, 2, 16, 2),
                      ("c", "c", "na1", *[False] * 5, fb_c, 0, 20, *mvp, 8, 10, 2)))  # fmt: skip

    def board_for(games, mark):
        shares = rounds.share_counts(games, {(n, "na1") for n in "abc"})
        return svc._share_board(players, shares, mark)

    games = [game(2, 4, 4)] * svc.MIN_SHARE_GAMES + [game(0, 0, 4)]
    players = [{"name": n, "tag": "NA1", "rank": "Gold 1"} for n in "abc"]
    board = board_for(games, "fb")
    assert [(p["name"], p["count"], p["rounds"], p["place"]) for p in board] == [
        ("c", 84, 420, 1),
        ("b", 80, 420, 2),
        ("a", 40, 420, 3),
    ]  # by share, not count: more games don't mean a higher place
    assert board[0]["rate"] == 84 / 420
    few = board_for(games[: svc.MIN_SHARE_GAMES - 1], "fb")
    assert few == []  # not enough games yet
    mvp = board_for(games, "mvp")  # a share of games, not rounds
    assert [(p["name"], p["count"], p["games"], p["rate"]) for p in mvp][0] == (
        "c",
        21,
        21,
        1.0,
    )
