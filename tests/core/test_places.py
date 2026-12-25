from butterbot.core.embeds import place_label
from butterbot.core.places import placed


def test_equal_scores_share_a_place_and_the_next_score_is_next():
    rows = [{"pi": 6}, {"pi": 2}, {"pi": 1}, {"pi": 1}, {"pi": 1}, {"pi": 0}]
    assert [r["place"] for r in placed(rows, lambda r: r["pi"])] == [1, 2, 3, 3, 3, 4]
    assert placed([], lambda r: r) == []


def test_place_labels():
    assert [place_label(n) for n in (1, 2, 3, 4, 12)] == [
        "🥇", "🥈", "🥉", "` 4.`", "`12.`"
    ]  # fmt: skip


def test_tied_players_share_a_place_on_games_pied():
    from butterbot.features.valorant.views import pi_lines

    rows = placed(
        [
            {"name": n, "tag": "NA1", "count": pi}
            for n, pi in [("a", 2), ("b", 1), ("c", 1)]
        ],
        lambda r: r["count"],
    )
    lines = pi_lines(rows, 0).splitlines()[1:]
    assert not any(m in pi_lines(rows, 0) for m in "🥇🥈🥉")  # the place says it
    assert [line.split("`")[1].split()[0] for line in lines] == ["1", "2", "2"]
