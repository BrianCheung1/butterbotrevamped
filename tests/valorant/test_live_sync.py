"""/valorant stats from live pages: saving, resuming, and falling back."""

import pytest

from butterbot.features.valorant import rules, views
from butterbot.features.valorant import service as service_module
from butterbot.features.valorant.api import RateLimited
from butterbot.features.valorant.repository import MatchRepository
from butterbot.features.valorant.service import ValorantService
from tests.valorant.test_rules import NOW, iso, stored_match

MMR = {
    "data": {
        "account": {"name": "BoB", "tag": "NA1", "puuid": "me"},
        "current": {"tier": {"id": 14, "name": "Gold 3"}, "rr": 40},
    }
}


def v4(match_id, hours_ago, season="e9a3", won=13, lost=5):
    return {
        "metadata": {
            "match_id": match_id,
            "started_at": iso(hours_ago),
            "map": {"name": "Ascent"},
            "queue": {"name": "Competitive"},
            "season": {"short": season},
        },
        "players": [
            {"puuid": "me", "name": "BoB", "tag": "NA1", "team_id": "Red",
             "agent": {"name": "Jett"}, "tier": {"id": 14, "name": "Gold 3"},
             "stats": {"score": 5400, "kills": 20, "deaths": 10, "assists": 4,
                       "headshots": 10, "bodyshots": 30, "legshots": 0,
                       "damage": {"dealt": 2700}}},
            {"puuid": "you", "name": "Al", "tag": "1", "team_id": "Blue",
             "agent": {"name": "Sova"}, "tier": {"id": 12, "name": "Gold 1"},
             "stats": {"score": 3600}},
        ],
        "teams": [
            {"team_id": "Red", "rounds": {"won": won}},
            {"team_id": "Blue", "rounds": {"won": lost}},
        ],
        "kills": [
            {"round": 0, "time_in_round_in_ms": 900,
             "killer": {"puuid": "you"}, "victim": {"puuid": "me"}},
            {"round": 0, "time_in_round_in_ms": 100,
             "killer": {"puuid": "me"}, "victim": {"puuid": "you"}},
        ],
    }  # fmt: skip


class LiveApi:
    """Pages over `history` (newest first); `fail_at` lists call numbers
    (0-based) that answer 429."""

    def __init__(self, history, fail_at=(), stored=None):
        self.history = history
        self.fail_at = set(fail_at)
        self.stored = stored or []
        self.calls = []

    async def live_matches(self, name, tag, region, start=0):
        call = len(self.calls)
        self.calls.append(start)
        if call in self.fail_at:
            raise RateLimited(30)
        return self.history[start : start + 10]

    async def mmr(self, name, tag, region):
        return MMR

    async def matches(self, name, tag, region):
        return {"data": self.stored}

    async def matches_by_id(self, ids):
        return {}


@pytest.fixture
def matches_repo(db):
    return MatchRepository(db)


def stats(api, repo, period="act"):
    return ValorantService(api, None, repo).stats("bob", "na1", "na", period, NOW)


def history(current=25, older=15):
    return [v4(f"n{i}", i + 1) for i in range(current)] + [
        v4(f"o{i}", 500 + i, season="e9a2") for i in range(older)
    ]


def test_from_v4_record():
    record = rules.from_v4(v4("a", 1), "me")
    assert record["teams"] == {"red": 13, "blue": 5}
    assert record["stats"]["damage"] == {"made": 2700}
    detail = rules.record_detail(record)
    assert detail.first_bloods == {"me": 1} and detail.first_deaths == {"you": 1}
    assert detail.placement("me") == 1
    assert rules.from_v4(v4("a", 1), "nobody") is None


async def test_first_lookup_pages_to_the_start_of_the_act(matches_repo):
    api = LiveApi(history())
    report = await stats(api, matches_repo)
    assert api.calls == [0, 10, 20]  # page 3 reaches the older act
    assert report.totals.matches == 25
    assert len(report.details) == 25  # first bloods for every match
    assert report.complete_from is None and report.source == "live"
    assert report.latest_details  # the scoreboard comes from the live page
    assert views.scoreboard_embed(report.latest_details, "me") is not None


async def test_repeat_lookup_reads_one_page_and_adds_new_games(matches_repo):
    games = history()
    api = LiveApi(games)
    await stats(api, matches_repo)
    api.history = [v4("new", 0.5)] + games
    api.calls = []
    report = await stats(api, matches_repo)
    assert api.calls == [0]
    assert report.totals.matches == 26


async def test_page_budget_then_resume(matches_repo, monkeypatch):
    monkeypatch.setattr(service_module, "MAX_PAGES", 2)
    api = LiveApi(history(current=45, older=0))
    first = await stats(api, matches_repo)
    assert first.totals.matches == 20 and first.complete_from is not None
    assert "Run it again" in views.stats_overview(first).footer.text
    api.calls = []
    second = await stats(api, matches_repo)
    assert api.calls == [0, 20]  # newest page, then on from where it stopped
    assert second.totals.matches == 30
    third = await stats(api, matches_repo)
    assert third.totals.matches == 40
    fourth = await stats(api, matches_repo)
    assert fourth.totals.matches == 45 and fourth.complete_from is None


async def test_rate_limit_mid_way_keeps_what_loaded(matches_repo):
    api = LiveApi(history(), fail_at={1})
    report = await stats(api, matches_repo)
    assert report.totals.matches == 10 and report.complete_from is not None
    api.fail_at = set()
    api.calls = []
    report = await stats(api, matches_repo)
    assert report.totals.matches == 25 and report.complete_from is None


async def test_busy_api_shows_saved_matches(matches_repo):
    api = LiveApi(history())
    await stats(api, matches_repo)
    api.fail_at = {len(api.calls)}
    report = await stats(api, matches_repo)
    assert report.source == "saved" and report.totals.matches == 25
    assert "saved matches" in views.stats_overview(report).footer.text


async def test_busy_api_with_nothing_saved_uses_the_stored_list(matches_repo):
    api = LiveApi([], fail_at={0}, stored=[stored_match("s", 1, 13, 5)])
    report = await stats(api, matches_repo)
    assert report.source == "stored" and report.totals.matches == 1


async def test_last_24_hours_stops_after_one_page(matches_repo):
    api = LiveApi(history())
    report = await stats(api, matches_repo, period="day")
    assert api.calls == [0, 10, 20]  # page 3 goes past the window
    assert report.totals.matches == 24  # matches 1-24 hours ago


async def test_paging_stops_while_quota_is_low(matches_repo):
    api = LiveApi(history())
    api.quota_left = lambda: 5
    report = await stats(api, matches_repo)
    assert api.calls == [0] and report.totals.matches == 10
    assert report.complete_from is not None  # the rest loads next time
    api.quota_left = lambda: None
    api.calls = []
    report = await stats(api, matches_repo)
    assert report.totals.matches == 25


async def test_stats_message_finishes_loading_by_itself(matches_repo, monkeypatch):
    from butterbot.features.valorant import cog as cog_module

    monkeypatch.setattr(service_module, "MAX_PAGES", 2)

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(cog_module.asyncio, "sleep", no_wait)
    api = LiveApi(history())
    api.quota_resets_in = lambda: 0
    svc = ValorantService(api, None, matches_repo)
    first = await svc.stats("bob", "na1", "na", "act", NOW)
    assert first.totals.matches == 20 and first.complete_from

    edits = []

    class Message:
        async def edit(self, **kwargs):
            edits.append(kwargs["embed"])

    view = views.StatsView(first, 1, loading=True)
    assert "updates by itself" in view.embed().footer.text
    view.tab = "matches"
    view.message = Message()
    cog = object.__new__(cog_module.Valorant)
    cog.api, cog.service = api, svc
    monkeypatch.setattr(
        svc, "stats", lambda *a: ValorantService.stats(svc, *a, now=NOW)
    )
    await cog._finish_loading(view, "bob", "na1", "na", "act")
    assert view.report.totals.matches == 25 and not view.loading
    assert view.tab == "matches" and len(view.matches) == 4  # 25 matches, 8 a page
    assert len(edits) == 1  # the rest loaded in one pass
