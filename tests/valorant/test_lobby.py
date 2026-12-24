"""/valorant stats placement, MVPs, streaks, party record, who you queue with
and lobby ranks, from saved games."""

from butterbot.features.valorant import breakdowns, rules, views
from tests.valorant.test_live_sync import v4


def game(match_id, won=True, party=("me",), tiers=None, my_score=5400):
    """A saved game: "me" (Red) with "mate" on Red and "you" on Blue; the
    players in `party` queued together."""
    raw = v4(match_id, 1, won=13 if won else 5, lost=5 if won else 13, also=("mate",))
    for p in raw["players"]:
        p["party_id"] = "P1" if p["puuid"] in party else f"solo-{p['puuid']}"
        if tiers and p["puuid"] in tiers:
            p["tier"] = {"id": tiers[p["puuid"]], "name": "?"}
    raw["players"][0]["stats"]["score"] = my_score
    return rules.compact_game(raw)


def totals_for(games):
    records = [rules.record_for(g, "me") for g in games]
    details = {r["meta"]["id"]: rules.record_detail(r) for r in records}
    return rules.totals(records, details, "me")


def test_placement_mvp_and_top3():
    # 5400 tops the lobby; 2000 is below mate (3000) and you (3600): third.
    t = totals_for([game("a"), game("b"), game("c", my_score=2000)])
    assert (t.places, t.mvp, t.top3) == (3, 2, 3)
    assert breakdowns.placement(t) == "#1.7"


def test_longest_streaks_in_match_order():
    results = [True, True, True, False, True, False, False]
    t = totals_for([game(str(i), won=w) for i, w in enumerate(results)])
    assert (t.win_streak, t.loss_streak) == (3, 2)


def test_solo_party_and_who_you_queue_with():
    games = [game("a", party=("me", "mate")), game("b", won=False, party=("me", "mate")),
             game("c", party=("me", "mate")), game("d")]  # fmt: skip
    t = totals_for(games)
    assert t.solo == [1, 0, 0] and t.party == [2, 1, 0]
    assert t.partners == {"mate": [2, 1, 0, "mate#NA1"]}
    text = views._party_and_lobby(t)
    assert "Solo `1W-0L` 100% • With a party `2W-1L` 67%" in text
    assert "mate#NA1         3  2W-1L   67%" in text  # a row of the table


def test_partners_need_three_games():
    t = totals_for([game("a", party=("me", "mate")), game("b", party=("me", "mate"))])
    assert "mate#NA1" not in views._party_and_lobby(t)


def test_lobby_ranks_leave_out_unrated():
    tiers = {"me": 20, "mate": 18, "you": 0}  # "you" is unrated
    t = totals_for([game("a", tiers=tiers), game("b", tiers={**tiers, "you": 21})])
    assert (t.own_tiers, t.team_tiers, t.enemy_tiers) == ([20, 20], [18, 18], [21])
    assert views._party_and_lobby(t).endswith(
        "Average rank • You **Diamond 3** • Teammates **Diamond 1** • "
        "Enemies **Ascendant 1**"
    )


def test_details_from_a_v2_match_carry_teams_tiers_and_parties():
    detail = rules.match_detail({"data": {
        "teams": {"red": {"rounds_won": 13}, "blue": {"rounds_won": 5}},
        "players": {"all_players": [
            {"puuid": "me", "name": "BoB", "tag": "NA1", "team": "Red",
             "currenttier": 14, "party_id": "P", "stats": {"score": 5000}},
            {"puuid": "you", "name": "Al", "tag": "EU", "team": "Blue",
             "currenttier": 15, "party_id": "Q", "stats": {"score": 4000}},
        ]},
    }})  # fmt: skip
    assert detail.teams == {"me": "red", "you": "blue"}
    assert detail.tiers == {"me": 14, "you": 15}
    assert detail.parties == {"me": "P", "you": "Q"}
    assert detail.names == {"me": "BoB#NA1", "you": "Al#EU"}


def test_old_details_without_lobby_data_add_nothing():
    old = rules.MatchDetail({"me": 300}, {}, {})
    t = rules.totals(
        [{"meta": {"id": "a"}, "stats": {"team": "Red"}, "teams": {"red": 13}}],
        {"a": old},
        "me",
    )
    assert t.places == 1 and t.party == [0, 0, 0] and not t.own_tiers
    assert views._party_and_lobby(t) == ""
