"""/valorant stats from Riot's match list and shared saved games; the request queue."""

import asyncio

import pytest

from butterbot.features.valorant import api as api_module
from butterbot.features.valorant import rules, views
from butterbot.features.valorant.api import (
    LATER,
    NOW,
    HenrikClient,
    PriorityLock,
    RateLimited,
)
from butterbot.features.valorant.repository import GameRepository
from butterbot.features.valorant.service import ValorantService
from tests.valorant.test_rules import NOW as T0
from tests.valorant.test_rules import iso, stored_match


def v4(match_id, hours_ago, season="e9a3", won=13, lost=5, also=()):
    """A v4 game with "me" (Red) and "you" (Blue), plus extra Red players."""

    def player(puuid, name, team, score):
        return {"puuid": puuid, "name": name, "tag": "NA1", "team_id": team,
                "agent": {"name": "Jett"}, "tier": {"id": 14, "name": "Gold 3"},
                "stats": {"score": score, "kills": 20, "deaths": 10, "assists": 4,
                          "headshots": 10, "bodyshots": 30, "legshots": 0,
                          "damage": {"dealt": 2700}}}  # fmt: skip

    return {
        "metadata": {
            "match_id": match_id,
            "started_at": iso(hours_ago),
            "map": {"name": "Ascent"},
            "queue": {"name": "Competitive"},
            "season": {"short": season},
        },
        "players": [player("me", "BoB", "Red", 5400), player("you", "Al", "Blue", 3600)]
        + [player(p, p, "Red", 3000) for p in also],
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


def ms(game) -> int:
    return int(rules.parse_time(game["metadata"]["started_at"]).timestamp() * 1000)


class FakeApi:
    """Riot's list covers the newest `listed` games; pages and single games
    cover all of `games` (newest first). Logs (kind, arg) per call."""

    def __init__(self, games, listed=None, fail=(), stored=None):
        self.games = games
        self.listed = len(games) if listed is None else listed
        self.fail = set(fail)  # kinds that answer 429
        self.stored = stored or []
        self.calls = []

    def _log(self, kind, arg):
        self.calls.append((kind, arg))
        if kind in self.fail:
            raise RateLimited(30)

    def _mine(self, puuid, games):
        return [g for g in games if any(p["puuid"] == puuid for p in g["players"])]

    async def mmr(self, name, tag, region):
        return {"data": {"account": {"name": name, "tag": tag, "puuid": name},
                         "current": {"tier": {"id": 14, "name": "Gold 3"}, "rr": 40}}}  # fmt: skip

    async def account(self, name, tag):
        return {"data": {"puuid": name}}

    async def history(self, puuid, region, start, priority=NOW):
        self._log("list", start)
        mine = self._mine(puuid, self.games[: self.listed])
        rows = mine[start : start + 20]
        return {"data": {"Total": len(mine), "History": [
            {"MatchID": g["metadata"]["match_id"], "GameStartTime": ms(g)} for g in rows
        ]}}  # fmt: skip

    async def live_matches(self, name, tag, region, start=0, priority=NOW, cost=11):
        self._log("page", start)
        return self._mine(name, self.games)[start : start + 10]

    async def game(self, match_id, region, priority=NOW):
        self._log("game", match_id)
        return next(g for g in self.games if g["metadata"]["match_id"] == match_id)

    async def matches(self, name, tag, region):
        return {"data": self.stored}

    async def matches_by_id(self, ids):
        return {}


@pytest.fixture
def games_repo(db):
    return GameRepository(db)


def stats(api, repo, period="act", who="me", background=False):
    return ValorantService(api, None, repo).stats(
        who, "NA1", "na", period, T0, background=background
    )


async def load_all(api, repo, period="act", who="me"):
    report = await stats(api, repo, period, who)
    for _ in range(20):
        if not report.complete_from:
            break
        report = await stats(api, repo, period, who, background=True)
    return report


def season_games(current=25, older=15, also=()):
    return [v4(f"n{i}", i + 1, also=also) for i in range(current)] + [
        v4(f"o{i}", 500 + i, season="e9a2", also=also) for i in range(older)
    ]


# ---------------- Rules ----------------


def test_compact_game_and_record():
    game = rules.compact_game(v4("a", 1))
    assert game["rounds"] == {"red": 13, "blue": 5}
    record = rules.record_for(game, "me")
    assert record["stats"]["damage"] == {"made": 2700}
    detail = rules.record_detail(record)
    assert detail.first_bloods == {"me": 1} and detail.first_deaths == {"you": 1}
    assert detail.placement("me") == 1
    assert rules.record_for(game, "nobody") is None


def test_history_entries_and_times():
    game = v4("a", 1)
    rows, total = rules.history_entries(
        {"data": {"Total": 7, "History": [{"MatchID": "a", "GameStartTime": ms(game)}]}}
    )
    assert rows == [("a", game["metadata"]["started_at"])] and total == 7


# ---------------- Lookups ----------------


async def test_first_answer_downloads_one_page(games_repo):
    api = FakeApi(season_games())
    report = await stats(api, games_repo)
    assert api.calls == [("list", 0), ("page", 0)]
    assert report.totals.matches == 10 and report.complete_from
    assert report.latest_details and report.latest_detail.first_bloods == {"me": 1}
    board = views.scoreboard_embed(report.latest_details, "me", report.latest_detail)
    assert board.fields


async def test_background_passes_finish_the_act(games_repo):
    api = FakeApi(season_games())
    report = await load_all(api, games_repo)
    assert report.totals.matches == 25 and report.complete_from is None
    assert len(report.details) == 25  # first bloods for every game
    assert not [c for c in api.calls if c[0] == "game"]  # whole pages, no singles


async def test_a_duo_partner_reuses_the_shared_games(games_repo):
    api = FakeApi(season_games(also=("duo",)))
    await load_all(api, games_repo)
    api.calls = []
    report = await load_all(api, games_repo, who="duo")
    assert report.totals.matches == 25
    assert {kind for kind, _ in api.calls} == {"list"}  # nothing downloaded again


async def test_repeat_lookup_fetches_only_the_new_game(games_repo):
    games = season_games()
    api = FakeApi(games)
    await load_all(api, games_repo)
    api.games = [v4("new", 0.5)] + games
    api.calls = []
    report = await stats(api, games_repo)
    assert api.calls == [("list", 0), ("game", "new")]
    assert report.totals.matches == 26 and report.complete_from is None


async def test_past_the_end_of_riots_list_pages_go_deeper(games_repo):
    api = FakeApi(season_games(), listed=20)
    report = await load_all(api, games_repo)
    assert report.totals.matches == 25 and report.complete_from is None
    assert ("page", 20) in api.calls


async def test_last_24_hours(games_repo):
    api = FakeApi(season_games())
    report = await load_all(api, games_repo, period="day")
    assert report.totals.matches == 24  # games 1-24 hours ago
    assert report.complete_from is None


async def test_busy_api_shows_saved_games(games_repo):
    api = FakeApi(season_games())
    await load_all(api, games_repo)
    api.fail = {"list"}
    report = await stats(api, games_repo)
    assert report.source == "saved" and report.totals.matches == 25
    assert "saved matches" in views.stats_overview(report).footer.text


async def test_busy_api_with_nothing_saved_uses_the_stored_list(games_repo):
    api = FakeApi([], fail={"list"}, stored=[stored_match("s", 1, 13, 5)])
    report = await stats(api, games_repo)
    assert report.source == "stored" and report.totals.matches == 1


async def test_stats_message_finishes_loading_by_itself(games_repo):
    from butterbot.features.valorant import cog as cog_module

    api = FakeApi(season_games())
    svc = ValorantService(api, None, games_repo)
    first = await svc.stats("me", "NA1", "na", "act", T0)
    edits = []

    class Message:
        async def edit(self, **kwargs):
            edits.append(kwargs["embed"])

    view = views.StatsView(first, 1, loading=True)
    assert "updates by itself" in view.embed().footer.text
    view.tab = "matches"
    view.message = Message()
    cog = object.__new__(cog_module.Valorant)
    cog.api = api

    class Service:
        async def stats(self, *args, background=False):
            return await svc.stats(*args, T0, background=background)

    cog.service = Service()
    await cog._finish_loading(view, "me", "NA1", "na", "act")
    assert view.report.totals.matches == 25 and not view.loading
    assert view.tab == "matches" and len(view.matches) == 4  # 25 games, 8 a page
    assert edits


# ---------------- The request queue ----------------


async def test_priority_lock_serves_people_before_background():
    lock = PriorityLock()
    await lock.acquire(NOW)
    order = []

    async def wait(name, priority):
        await lock.acquire(priority)
        order.append(name)
        lock.release()

    tasks = [asyncio.create_task(wait("bg", LATER))]
    await asyncio.sleep(0)
    tasks.append(asyncio.create_task(wait("person", NOW)))
    await asyncio.sleep(0)
    lock.release()
    await asyncio.gather(*tasks)
    assert order == ["person", "bg"]


async def test_queued_request_waits_for_the_reset_instead_of_failing(monkeypatch):
    client = HenrikClient(api_key="k")
    sent, slept = [], []

    async def request(path, key, body=None):
        sent.append(path)
        return {"data": []}

    async def sleep(seconds):
        slept.append(seconds)
        client._quota = None  # the minute reset

    client._request = request
    monkeypatch.setattr(api_module.asyncio, "sleep", sleep)
    client._quota = (5, api_module.time.monotonic() + 30)
    await client.live_matches("bob", "1", "na", priority=LATER)  # needs 11 + reserve
    assert slept and sent


async def test_queued_request_retries_after_a_429(monkeypatch):
    client = HenrikClient(api_key="k")
    answers = [RateLimited(1), {"data": [{"x": 1}]}]

    async def request(path, key, body=None):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def sleep(seconds):
        client._quota = None

    client._request = request
    monkeypatch.setattr(api_module.asyncio, "sleep", sleep)
    assert await client.live_matches("bob", "1", "na") == [{"x": 1}]
