"""The 1.21.0 review: rank details, averages, recent form, the RR chart, the
starting RR, and finding a player's region and puuid."""

from datetime import timedelta
from io import BytesIO

import pytest
from PIL import Image

from butterbot.features.valorant import api as api_module
from butterbot.features.valorant import breakdowns, chart, rules, views
from butterbot.features.valorant.api import ApiUnavailable, PlayerNotFound
from butterbot.features.valorant.service import ValorantService
from tests.valorant.test_rules import NOW, iso, stored_match

# ---------------- Rank details ----------------


def mmr(tier=(14, "Gold 3"), rr=54, **data):
    current = {"tier": {"id": tier[0], "name": tier[1]}, "rr": rr}
    current |= data.pop("current", {})
    return {"data": {"current": current, **data}}


def test_rank_shows_peak_and_rr_to_go():
    rank = rules.parse_rank(mmr(
        peak={"season": {"short": "e10a2"}, "tier": {"name": "Platinum 1"}},
        seasonal=[{"season": {"short": "e11a1"}, "wins": 5, "games": 9}],
    ))  # fmt: skip
    assert rank.peak == "Platinum 1 (V25 Act 2)"
    assert rank.to_next == 46
    line = views._rank_line(rank)
    assert line.startswith("`Gold 3` `54 RR` (46 to rank up)")
    assert line.endswith("-# 🏔️ Peak Platinum 1 (V25 Act 2)")
    assert "This act" not in line  # Riot's act record is left out


def test_immortal_has_no_rr_cap_and_shows_the_leaderboard():
    rank = rules.parse_rank(mmr(
        (24, "Immortal 1"), 140,
        current={"leaderboard_placement": {"rank": 1234}},
    ))  # fmt: skip
    assert rank.to_next is None and rank.leaderboard == 1234
    assert "#1,234 on the leaderboard" in views._rank_line(rank)
    assert "-#" not in views._rank_line(rank)  # no peak


def test_unrated_has_nothing_to_rank_up_to():
    assert rules.parse_rank(mmr((0, "Unrated"), 0)).to_next is None


def test_tiers_and_elo():
    assert rules.tier_name(14) == "Gold 3" and rules.tier_name(3) == "Iron 1"
    assert rules.elo_tier(1150) == 14 and rules.elo_tier(-5) == 3
    assert rules.elo_tier(9999) == rules.IMMORTAL


# ---------------- /valorant mmr ----------------


def history(*changes, first_elo=1150):
    """MMR history rows, newest first, for games 1 hour apart ending now."""
    rows, elo = [], first_elo
    for i, change in enumerate(changes):  # oldest first
        if i:
            elo += change
        rows.insert(0, {"match_id": str(i), "date": iso(len(changes) - i),
                        "elo": elo, "last_change": change})  # fmt: skip
    return rows


def test_the_first_game_counts_when_nothing_came_before_it():
    """The start is before the first game's change, not after it."""
    s = rules.summarize_mmr(history(20, -10, 15), NOW - timedelta(days=7))
    assert s.start_elo == 1130 and s.start_rank == "Gold 3"
    assert s.rr_change == 25  # +20 -10 +15
    assert (round(s.avg_gain), s.avg_loss) == (18, -10.0)


def test_no_losses_means_no_average_loss():
    s = rules.summarize_mmr(history(20, 15), NOW - timedelta(days=7))
    assert s.avg_loss is None
    assert views._per_result(s) == "Average per win `+18 RR`"


@pytest.mark.parametrize("games, first_elo", [(1, 1150), (3, 1150), (40, 1150),
                                              (5, 2250)])  # fmt: skip
def test_the_chart_is_a_png(games, first_elo):
    changes = [(-1) ** i * (10 + i) for i in range(games)]
    summary = rules.summarize_mmr(
        history(*changes, first_elo=first_elo), NOW - timedelta(days=7)
    )
    image = Image.open(BytesIO(chart.rr_chart(summary)))
    assert image.format == "PNG" and image.size == (chart.WIDTH, chart.HEIGHT)


# ---------------- /valorant stats ----------------


def totals(*matches):
    return rules.totals(list(matches))


def played(made, received, red=13, blue=5):
    m = stored_match("m", 1, red, blue)
    m["stats"]["damage"] = {"made": made, "received": received}
    return m


def test_averages_per_game_and_per_round():
    t = totals(played(3000, 2000), played(1500, 2500, red=5, blue=13))
    text = breakdowns.numbers(t)
    assert "K/D/A `20.0/10.0/5.0` a game" in text
    assert "DDΔ     +0" in text  # 4500 dealt, 4500 taken
    assert f"HS    {t.hs:.0f}%" in text


def test_no_ddelta_when_a_game_doesnt_say_damage_taken():
    old = played(3000, 0)
    old["stats"]["damage"] = {"made": 3000}  # saved before damage taken was kept
    assert totals(old, played(3000, 2000)).dd_delta is None
    assert "DDΔ" not in breakdowns.numbers(totals(old))


def test_recent_form_newest_first():
    games = [stored_match(str(i), i, red=r, blue=b)
             for i, (r, b) in enumerate([(13, 5), (5, 13), (12, 12)])]  # fmt: skip
    assert views.form_line(games) == "**1W-1L-1D**"


# ---------------- Region and puuid ----------------


class Accounts:
    """An API that answers the account lookup with `answer` (or raises it)."""

    def __init__(self, answer, home="na", na_answer=None):
        self.answer = answer
        self.home = home  # the only region whose mmr knows the player
        self.na_answer = na_answer or PlayerNotFound()  # NA when it isn't home
        self.mmr_calls = []
        self.account_calls = 0

    async def account(self, name, tag):
        self.account_calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return {"data": self.answer}

    async def account_by_puuid(self, puuid):
        return {"data": self.by_puuid}

    async def mmr(self, name, tag, region, puuid=None, fresh=False):
        self.mmr_calls.append((region, puuid))
        if region != self.home:
            if isinstance(self.na_answer, Exception):
                raise self.na_answer
            return self.na_answer
        return mmr()


async def test_the_accounts_region_is_used_unless_one_is_given():
    service = ValorantService(Accounts({"puuid": "p1", "region": "EU"}), None)
    assert await service.locate("bob", "1") == ("eu", "p1")
    assert await service.locate("bob", "1", "ap") == ("ap", "p1")


async def test_a_failed_account_lookup_carries_on_by_name():
    service = ValorantService(Accounts(ApiUnavailable()), None)
    assert await service.locate("bob", "1", "eu") == ("eu", None)
    with pytest.raises(ApiUnavailable):  # no region given: don't guess NA
        await service.locate("bob", "1")
    with pytest.raises(PlayerNotFound):
        await ValorantService(Accounts(PlayerNotFound()), None).locate("x", "1")


async def test_the_refresh_asks_na_first_in_one_call():
    api = Accounts({"puuid": "p1", "region": "na"})
    assert await ValorantService(api, None)._current_rank("bob", "1")
    assert api.mmr_calls == [("na", None)] and api.account_calls == 0


@pytest.mark.parametrize(
    "na_answer",
    [PlayerNotFound(), {"data": {}}],  # not known, or no rank there
)
async def test_the_refresh_finds_players_outside_na(na_answer):
    api = Accounts({"puuid": "p1", "region": "eu"}, home="eu", na_answer=na_answer)
    assert await ValorantService(api, None)._current_rank("bob", "1")
    assert api.mmr_calls == [("na", None), ("eu", "p1")]


async def test_a_saved_puuid_finds_the_region_by_account():
    api = Accounts(PlayerNotFound(), home="eu")
    api.by_puuid = {"puuid": "p1", "region": "EU"}
    assert await ValorantService(api, None)._current_rank("bob", "1", "p1")
    assert api.mmr_calls == [("na", "p1"), ("eu", "p1")] and api.account_calls == 0


async def test_the_refresh_drops_only_players_the_account_lookup_cant_find():
    api = Accounts(PlayerNotFound(), home="eu")
    with pytest.raises(PlayerNotFound):
        await ValorantService(api, None)._current_rank("bob", "1")


def test_player_routes_use_the_puuid_when_known():
    path = api_module._player_path
    assert path("v3", "mmr", "eu", "bob", "1", "p1") == "/v3/by-puuid/mmr/eu/pc/p1"
    assert path("v3", "mmr", "eu", "bob", "1", None) == "/v3/mmr/eu/pc/bob/1"
    assert (
        path("v1", "stored-matches", "na", "bob", "1", "p1", platform=False)
        == "/v1/by-puuid/stored-matches/na/p1"
    )


async def test_stored_matches_ask_for_competitive_only(monkeypatch):
    client = api_module.HenrikClient(api_key="k")
    asked = []

    async def get(path, key, ttl, fresh=False, keep=True):
        asked.append((path, key, keep))
        return {}

    monkeypatch.setattr(client, "_get", get)
    await client.matches("Bob", "NA1", "na", "p1")
    await client.matches("Bob", "NA1", "na", "p1", keep=False)  # a job's read
    path = "/v1/by-puuid/stored-matches/na/p1?mode=competitive"
    assert asked == [
        (path, "matches:na:bob:na1", True),
        (path, "matches:na:bob:na1", False),
    ]


async def test_a_job_read_isnt_cached(monkeypatch):
    client = api_module.HenrikClient(api_key="k")

    async def request(path, key, body=None):
        return {"data": [1, 2, 3]}

    monkeypatch.setattr(client, "_request", request)
    await client.matches("Bob", "NA1", "na", "p1", keep=False)
    assert len(client.cache) == 0
    await client.matches("Bob", "NA1", "na", "p1")
    assert len(client.cache) == 1


def placement(hours_ago, result=None):
    row = {"match_id": f"p{hours_ago}", "date": iso(hours_ago), "elo": 0,
           "last_change": 0, "tier": {"id": 0, "name": "Unrated"}}  # fmt: skip
    return {**row, "result": result} if result else row


def test_placement_games_are_not_draws_and_move_no_rr():
    """New act: two placement games (0 RR, tier 0) after a Diamond 3 game."""
    diamond = {"match_id": "d", "date": iso(24 * 20), "elo": 1763,
               "last_change": 24, "tier": {"id": 20, "name": "Diamond 3"}}  # fmt: skip
    rows = [placement(1, "win"), placement(30), diamond]
    s = rules.summarize_mmr(rows, NOW - timedelta(days=7))
    assert (s.wins, s.losses, s.draws, s.placements) == (1, 0, 0, 2)
    assert s.rr_change == 0 and not s.rated  # not 0 - 1763
    assert s.win_rate == 1.0  # of the games with a known result
    rank = rules.Rank("Unrated", 0, 3, 0)
    text = views._mmr_summary_text(s, rank)
    assert text == "`1W-0L` 100% • 2 games (2 placement)"
    rows = views._rr_rows(s.matches).splitlines()[1:]
    assert [r.split("`")[0] for r in rows] == ["✅ ", "➖ "]  # no RR either way
    assert all("Placement" in r and "` -" in r for r in rows)


def test_rr_moves_from_the_rank_placements_gave():
    rows = [*history(20, -10), placement(30, "loss")]
    s = rules.summarize_mmr(rows, NOW - timedelta(days=7))
    # The game that ended placements (+20 to 1150) set the rank: it's a
    # placement game whose win comes from its change, and RR starts there.
    assert (s.wins, s.losses, s.placements) == (1, 2, 2)
    assert s.start_elo == 1150 and s.rr_change == -10
    assert len(chart._points(s)) == 2  # the start, then the one ranked game
