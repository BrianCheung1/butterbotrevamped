"""Valorant parsing and stats math, on small hand-made API payloads."""

from datetime import UTC, datetime, timedelta

import pytest

from butterbot.features.valorant import rules

NOW = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)


def iso(hours_ago: float) -> str:
    return (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def stored_match(
    match_id, hours_ago, red, blue, team="Red", season="e9a3", mode="Competitive",
    kills=20, deaths=10, assists=5, head=10, body=30, leg=0, score=5000, map_name="Ascent",
):  # fmt: skip
    return {
        "meta": {
            "id": match_id,
            "mode": mode,
            "map": {"name": map_name},
            "season": {"short": season},
            "started_at": iso(hours_ago),
        },
        "stats": {
            "puuid": "me",
            "team": team,
            "kills": kills,
            "deaths": deaths,
            "assists": assists,
            "score": score,
            "shots": {"head": head, "body": body, "leg": leg},
            "character": {"name": "Jett"},
        },
        "teams": {"red": red, "blue": blue},
    }


def test_parse_time_handles_z_and_microseconds():
    assert rules.parse_time("2026-01-10T12:00:00.123Z").tzinfo is not None
    assert rules.parse_time("2026-01-10T12:00:00") == NOW


@pytest.mark.parametrize(
    "code, expected",
    [
        ("e9a3", (9, 3)),
        ("e10a1", (10, 1)),
        ("e5aIV", (5, 4)),
        ("bad", (0, 0)),
        ("", (0, 0)),
    ],
)
def test_season_key(code, expected):
    assert rules.season_key(code) == expected


def test_latest_season_compares_numerically():
    matches = [stored_match("a", 1, 13, 5, season="e9a3"),
               stored_match("b", 2, 13, 5, season="e10a1")]  # fmt: skip
    assert rules.latest_season(matches) == "e10a1"


def test_parse_rank():
    rated = {"data": {"current": {"tier": {"name": "Gold 2"}, "rr": 45,
                                  "rank_protection_shields": 1}}}  # fmt: skip
    assert rules.parse_rank(rated) == rules.Rank("Gold 2", 45, 0, 1)
    placing = {"data": {"current": {"games_needed_for_rating": 3}}}
    assert rules.parse_rank(placing).name == "Unrated"
    with pytest.raises(ValueError):
        rules.parse_rank({"data": {}})


def test_is_stale_reads_sqlite_timestamps():
    assert rules.is_stale(None, NOW)
    assert rules.is_stale("2026-01-10 09:00:00", NOW)
    assert not rules.is_stale("2026-01-10 11:00:00", NOW)
    assert rules.is_stale("garbage", NOW)


def test_leaderboard_sorts_by_rank_then_rr_and_drops_unrated():
    players = [
        {"name": "a", "tag": "1", "rank": "Gold 1", "elo": 90},
        {"name": "b", "tag": "1", "rank": "Gold 2", "elo": 10},
        {"name": "c", "tag": "1", "rank": "Gold 2", "elo": 50},
        {"name": "d", "tag": "1", "rank": "Unrated", "elo": 0},
    ]
    assert [p["name"] for p in rules.sort_leaderboard(players)] == ["c", "b", "a"]


def test_merge_history_dedupes_and_sorts_newest_first():
    recent = {
        "data": {
            "history": [
                {"match_id": "1", "date": iso(1), "elo": 1010},
                {"match_id": "2", "date": iso(3), "elo": 990},
            ]
        }
    }
    stored = {"data": [{"match_id": "2", "date": iso(3), "elo": 990},
                       {"match_id": "3", "date": iso(2), "elo": 1000}]}  # fmt: skip
    assert [m["match_id"] for m in rules.merge_history(recent, stored)] == [
        "1",
        "3",
        "2",
    ]
    assert rules.merge_history(None, None) == []


def test_summarize_mmr_uses_the_match_before_the_window():
    history = [
        {"match_id": "3", "date": iso(1), "elo": 1030, "last_change": 20},
        {"match_id": "2", "date": iso(2), "elo": 1010, "last_change": -15},
        {"match_id": "1", "date": iso(20), "elo": 1025, "last_change": 0,
         "tier": {"name": "Gold 1"}},
    ]  # fmt: skip
    s = rules.summarize_mmr(history, NOW - timedelta(hours=12))
    assert (s.wins, s.losses, s.draws) == (1, 1, 0)
    assert s.start_elo == 1025 and s.start_rank == "Gold 1"
    assert s.rr_change == 5
    assert rules.summarize_mmr(history, NOW) is None


def test_rr_starts_from_the_game_that_ended_placements():
    """juicy#drop: placements this act, after Diamond 3 last act. The game
    that ended them shows Diamond 2 50 RR with no change: RR starts there,
    and it's a placement game (its saved result), not a draw."""
    unrated = {"tier": {"id": 0, "name": "Unrated"}, "elo": 0, "last_change": 0}
    history = [
        {"match_id": "8", "date": iso(1), "elo": 1631, "last_change": -19,
         "tier": {"id": 19, "name": "Diamond 2"}},
        {"match_id": "7", "date": iso(2), "elo": 1650, "last_change": 0,
         "tier": {"id": 19, "name": "Diamond 2"}},
        {"match_id": "6", "date": iso(3), **unrated},
        {"match_id": "5", "date": iso(4), **unrated},
        {"match_id": "1", "date": iso(10), "elo": 1763, "last_change": 24,
         "tier": {"id": 20, "name": "Diamond 3"}},
    ]  # fmt: skip
    s = rules.summarize_mmr(history, NOW - timedelta(hours=24))
    assert s.start_rank == "Diamond 2" and s.start_elo == 1650
    assert s.rr_change == -19
    assert [m["match_id"] for m in s.rated] == ["8"]
    # Last act's win still counts in the record, just not in the RR.
    assert s.placements == 3 and (s.wins, s.losses, s.draws) == (1, 1, 0)
    assert rules.history_result(s.matches[1]) is None  # not a draw
    # The period starting after placements: from the game that ended them.
    later = rules.summarize_mmr(history, NOW - timedelta(hours=1, minutes=30))
    assert later.start_elo == 1650 and later.rr_change == -19
    # Only last act's games and the placements in the period: no RR yet.
    old = rules.summarize_mmr(history[2:], NOW - timedelta(hours=24))
    assert old.start_rank == "Unrated" and old.rr_change == 0


def test_a_new_act_starts_rr_again_without_unrated_rows():
    d3 = {"id": 20, "name": "Diamond 3"}
    history = [
        {"match_id": "3", "date": iso(1), "elo": 1660, "last_change": 10,
         "tier": {"id": 19, "name": "Diamond 2"}, "season": {"short": "e11a6"}},
        {"match_id": "2", "date": iso(2), "elo": 1650, "last_change": 25,
         "tier": {"id": 19, "name": "Diamond 2"}, "season": {"short": "e11a6"}},
        {"match_id": "1", "date": iso(10), "elo": 1763, "last_change": 24,
         "tier": d3, "season": {"short": "e11a2"}},
    ]  # fmt: skip
    s = rules.summarize_mmr(history, NOW - timedelta(hours=24))
    assert s.start_elo == 1650 and s.rr_change == 10
    # Its saved game unknown, the change still says it was a win.
    assert rules.history_result(s.matches[1]) == "win"


def test_outcome_and_totals():
    matches = [
        stored_match("a", 1, red=13, blue=7, team="Red", map_name="Bind"),
        stored_match("b", 2, red=13, blue=7, team="Blue", map_name="Bind"),
        stored_match("c", 3, red=12, blue=12, team="Blue", map_name="Haven"),
    ]
    assert rules.outcome(matches[0]).result == "win"
    assert rules.outcome(matches[1]).result == "loss"
    t = rules.totals(matches)
    assert (t.wins, t.losses, t.draws) == (1, 1, 1)
    assert t.kd == 2.0
    assert t.hs == 25.0
    assert t.acs == pytest.approx(15000 / 64)
    bind = rules.group(matches, rules.map_of)["Bind"]
    assert [m["meta"]["id"] for m in bind] == ["a", "b"]


def test_outcome_survives_missing_teams():
    match = {"stats": {"team": "Red"}, "teams": {"red": 5}}
    assert rules.outcome(match) == rules.Outcome(5, 0)


def test_filter_matches():
    matches = [
        stored_match("a", 1, 13, 5),
        stored_match("b", 30, 13, 5),
        stored_match("c", 1, 13, 5, mode="Unrated"),
        stored_match("d", 1, 13, 5, season="e9a2"),
    ]
    since = NOW - timedelta(hours=12)
    kept = rules.filter_matches(matches, mode="Competitive", season="e9a3", since=since)
    assert [m["meta"]["id"] for m in kept] == ["a"]


def test_match_detail_acs_first_bloods_and_placement():
    details = {
        "data": {
            "teams": {"red": {"rounds_won": 3}, "blue": {"rounds_won": 2}},
            "players": {"all_players": [
                {"puuid": "me", "stats": {"score": 1500}},
                {"puuid": "you", "stats": {"score": 1000}},
                {"puuid": "them", "stats": {"score": 2000}},
            ]},
            "rounds": [
                {"player_stats": [{"kill_events": [
                    {"kill_time_in_round": 500, "killer_puuid": "you", "victim_puuid": "me"},
                    {"kill_time_in_round": 100, "killer_puuid": "me", "victim_puuid": "them"},
                ]}]},
                {"player_stats": []},
            ],
        }
    }  # fmt: skip
    d = rules.match_detail(details)
    assert d.acs == {"me": 300, "you": 200, "them": 400}
    assert d.first_bloods == {"me": 1} and d.first_deaths == {"them": 1}
    assert d.placement("me") == 2
    assert d.placement("nobody") is None


def test_equal_scores_share_a_place():
    """Like the leaderboard's Match MVP: two on the top score are both #1
    (MVP), the next is #3. Raw scores, so ACS that rounds the same doesn't
    tie; details saved without scores rank by ACS."""
    from butterbot.features.valorant.rules import MatchDetail

    d = MatchDetail({"a": 250, "b": 250, "c": 250, "d": 100}, {}, {},
                    scores={"a": 5000, "b": 5000, "c": 4990, "d": 2000})  # fmt: skip
    assert [d.placement(p) for p in "abcd"] == [1, 1, 3, 4]
    old = MatchDetail({"a": 250, "b": 250, "d": 100}, {}, {})
    assert [old.placement(p) for p in "abd"] == [1, 1, 3]
