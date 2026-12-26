"""/valorant stats from Riot's match list and shared saved games; the request queue."""

import asyncio
from datetime import timedelta

import pytest

from butterbot.features.valorant import api as api_module
from butterbot.features.valorant import rules, views
from butterbot.features.valorant.api import (
    LATER,
    NOW,
    HenrikClient,
    PlayerNotFound,
    PriorityLock,
    RateLimited,
)
from butterbot.features.valorant.repository import GameRepository
from butterbot.features.valorant.service import ValorantService
from tests.fakes import items, layout_text, page_parts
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
        self.missing = set()  # games HenrikDev answers 404 for

    def _log(self, kind, arg):
        self.calls.append((kind, arg))
        if kind in self.fail:
            raise RateLimited(30)

    def _mine(self, puuid, games):
        return [g for g in games if any(p["puuid"] == puuid for p in g["players"])]

    async def mmr(self, name, tag, region, puuid=None, fresh=False):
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

    async def live_matches(
        self, name, tag, region, start=0, priority=NOW, cost=11, puuid=None
    ):
        self._log("page", start)
        page = self._mine(name, self.games)[start : start + 10]
        return [g for g in page if g["metadata"]["match_id"] not in self.missing]

    async def game(self, match_id, region, priority=NOW):
        self._log("game", match_id)
        if match_id in self.missing:
            raise PlayerNotFound(match_id)  # HenrikDev's 404 for one game
        return next(g for g in self.games if g["metadata"]["match_id"] == match_id)

    async def matches(self, name, tag, region, puuid=None, fresh=False, keep=True):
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
    for _ in range(30):
        if report.complete:
            break
        report = await stats(api, repo, period, who, background=True)
    return report


def summary(game, who="me"):
    """HenrikDev's stored summary of a game: no first bloods."""
    record = rules.record_for(rules.compact_game(game), who)
    record.pop("detail")
    return record


def season_games(current=25, older=15, also=()):
    return [v4(f"n{i}", i + 1, also=also) for i in range(current)] + [
        v4(f"o{i}", 500 + i, season="e9a2", also=also) for i in range(older)
    ]


# ---------------- Rules ----------------


def test_compact_game_and_record():
    game = rules.compact_game(v4("a", 1))
    assert game["rounds"] == {"red": 13, "blue": 5}
    record = rules.record_for(game, "me")
    assert record["stats"]["damage"] == {"made": 2700, "received": 0}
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


async def test_new_player_with_nothing_stored_loads_then_shows_totals(games_repo):
    api = FakeApi(season_games())
    first = await stats(api, games_repo)
    # The first answer only reads the list: nothing is downloaded yet.
    assert api.calls == [("list", 0), ("list", 20)]
    assert first.expected == 40 and not first.expected_exact and first.loaded == 0
    second = await stats(api, games_repo, background=True)
    # The act's first game isn't known until older games are downloaded.
    assert second.loaded == 10 and not second.totals_complete  # no partial totals
    page = views.StatsScreen(second, 1, loading=True).current()
    assert "10 / up to 40" in page.headline
    assert "Updates by itself" in page.footnote
    assert not page.body
    report = await load_all(api, games_repo)
    assert report.complete and report.totals.matches == 25
    assert len(report.details) == 25
    assert not [c for c in api.calls if c[0] == "game"]  # whole pages, no singles


async def test_stored_summaries_give_the_totals_at_once(games_repo):
    games = season_games()
    stored = [summary(g) for g in games[:20]]  # HenrikDev has 20 of the 25
    api = FakeApi(games, stored=stored)
    first = await stats(api, games_repo)
    assert first.loaded == 20 and not first.totals_complete
    second = await stats(api, games_repo, background=True)
    assert second.totals_complete and second.totals.matches == 25
    # n20-n24 and the previous act's first games: one page finds the act's start.
    assert [c for c in api.calls if c[0] != "list"] == [("page", 20)]
    assert not second.complete  # first bloods still loading for the stored 20
    style = views.playstyle(second, loading=True)
    assert any("Loading (5 of 25" in v for v in page_parts(style).values())
    report = await load_all(api, games_repo)
    assert report.complete and len(report.details) == 25
    assert "🩸 Openers" in page_parts(views.playstyle(report))


async def test_older_games_only_henrikdev_stored(games_repo):
    # Riot's list stops at 20; HenrikDev's stored list reaches further back.
    games = season_games()
    api = FakeApi(games, listed=20, stored=[summary(g) for g in games])
    report = await stats(api, games_repo)
    assert report.totals_complete and report.totals.matches == 25


async def test_a_duo_partner_reuses_the_shared_games(games_repo):
    api = FakeApi(season_games(also=("duo",)))
    await load_all(api, games_repo)
    api.calls = []
    report = await load_all(api, games_repo, who="duo")
    assert report.complete and report.totals.matches == 25
    assert {kind for kind, _ in api.calls} == {"list"}  # nothing downloaded again


async def test_repeat_lookup_fetches_only_the_new_game(games_repo):
    games = season_games()
    api = FakeApi(games)
    await load_all(api, games_repo)
    api.games = [v4("new", 0.5)] + games
    api.calls = []
    report = await load_all(api, games_repo)
    assert [c for c in api.calls if c[0] != "list"] == [("game", "new")]
    assert report.complete and report.totals.matches == 26


async def test_a_looked_up_player_is_saved_for_autocomplete(db, games_repo):
    from butterbot.features.valorant.repository import PlayerRepository

    players = PlayerRepository(db)
    svc = ValorantService(FakeApi(season_games()), players, games_repo)
    await svc.stats("me", "NA1", "na", "act", T0)
    assert await players.search_names("m") == ["me"]
    assert await players.search_tags("me", "") == ["NA1"]  # as Riot writes it


async def test_every_game_is_saved_even_past_100(games_repo):
    games = season_games(current=120)
    api = FakeApi(games, stored=[summary(g) for g in games[:120]])
    report = await load_all(api, games_repo)
    assert report.complete and report.details_loaded == 120
    assert len(await games_repo.games([f"n{i}" for i in range(120)])) == 120
    assert "latest" not in views.stats_overview(report).footnote  # no "latest N" note


async def test_the_totals_are_added_up_off_the_event_loop(games_repo, monkeypatch):
    """A long history took ~200 ms to add up: on the loop, that froze every
    other command while it ran."""
    import threading

    from butterbot.features.valorant import service as service_module

    threads = []
    real = rules.totals

    def totals(*args, **kwargs):
        threads.append(threading.current_thread())
        return real(*args, **kwargs)

    monkeypatch.setattr(service_module.rules, "totals", totals)
    report = await load_all(FakeApi(season_games()), games_repo)
    assert report.totals.matches == 25
    assert threads and threading.main_thread() not in threads


async def test_a_game_henrikdev_cant_serve_is_skipped(games_repo):
    games = season_games()
    stored = [summary(g) for g in games[:25]]  # totals are all stored
    api = FakeApi(games, listed=20, stored=stored)
    api.missing = {"n3"}
    report = await load_all(api, games_repo)
    assert report.totals_complete and report.details_loaded == 24
    assert ("game", "n3") in api.calls  # tried, failed, others still loaded
    assert "🩸 Openers (from 24 of 25 games)" in page_parts(views.playstyle(report))


async def test_last_24_hours(games_repo):
    api = FakeApi(season_games())
    report = await load_all(api, games_repo, period="day")
    assert report.complete and report.totals.matches == 24  # games 1-24 hours ago


async def test_busy_api_shows_saved_games(games_repo):
    api = FakeApi(season_games())
    await load_all(api, games_repo)
    api.fail = {"list"}
    report = await stats(api, games_repo)
    assert report.source == "saved" and report.totals.matches == 25
    assert report.complete
    assert "saved games only" in views.stats_overview(report).footnote


async def test_busy_api_with_nothing_saved_uses_the_stored_list(games_repo):
    api = FakeApi([], fail={"list"}, stored=[stored_match("s", 1, 13, 5)])
    report = await stats(api, games_repo)
    assert report.source == "stored" and report.totals.matches == 1


async def test_games_that_wont_download_show_try_again(games_repo):
    api = FakeApi(season_games(), fail={"page", "game"})
    report = await stats(api, games_repo)
    assert report.loaded == 0 and not report.totals_complete
    page = views.StatsScreen(report, 1, loading=False).current()
    assert "Couldn't load" in page.name and "again" in page.headline


async def test_stats_message_finishes_loading_by_itself(games_repo):
    from butterbot.features.valorant import cog as cog_module

    api = FakeApi(season_games())
    svc = ValorantService(api, None, games_repo)
    first = await svc.stats("me", "NA1", "na", "act", T0)
    edits = []

    class Message:
        async def edit(self, **kwargs):
            assert kwargs["embed"] is None  # a V2 screen
            edits.append(layout_text(kwargs["view"]))

    assert (
        views.starting_embed("me", "NA1", "act").description
        == "Reading the match list for this act…"
    )
    view = views.StatsScreen(first, 1, loading=True)
    view.redraw()
    assert [c.label for c in items(view) if hasattr(c, "label")] == ["Tracker.gg"]
    view.message = Message()
    cog = object.__new__(cog_module.Valorant)
    cog.api = api

    class Service:
        async def stats(self, *args, background=False):
            return await svc.stats(*args, T0, background=background)

    cog.service = Service()
    await cog._finish_loading(view, "me", "NA1", "na", "act")
    assert view.report.complete and not view.loading
    assert view.report.totals.matches == 25
    assert [c.label for c in items(view) if hasattr(c, "label")][0] == "Overview"
    assert len(view.matches) == 4  # 25 games, 8 a page
    assert edits and "Loading" not in edits[-1]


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


# ---------------- Save games: leaderboard players' games ----------------


async def leaderboard(db, games_repo, api, names=("me", "you")):
    """A service whose leaderboard has these players (in every fake game)."""
    from butterbot.features.valorant.repository import PlayerRepository

    players = PlayerRepository(db)
    for name in names:
        await players.save(name, "NA1", "Gold 3", 40)
    return ValorantService(api, players, games_repo)


def list_reads(api, before=0):
    return sum(kind == "list" for kind, _ in api.calls[before:])


async def test_save_games_queues_both_lists_newest_first(db, games_repo):
    games = [v4(f"n{i}", 1 + i) for i in range(5)]  # Riot's list has these
    games += [v4(f"o{i}", 24 * 100 + i) for i in range(5)]  # an older act's
    stored = [stored_match(f"o{i}", 24 * 100 + i, 13, 5) for i in range(5)]
    api = FakeApi(games, listed=5, stored=stored)
    api.missing = {"o3"}  # HenrikDev won't serve this one
    service = await leaderboard(db, games_repo, api)
    result = await service.save_leaderboard_games(T0, budget=6)
    assert (result.saved, result.left, result.lists) == (6, 4, 2)
    got = [arg for kind, arg in api.calls if kind == "game"]
    assert got == ["n0", "n1", "n2", "n3", "n4", "o0"]  # newest first, each once
    reads = list_reads(api)
    result = await service.save_leaderboard_games(T0 + timedelta(hours=1), budget=6)
    assert (result.saved, result.left, result.lists) == (3, 0, 0)  # o3 isn't served
    assert list_reads(api) == reads  # lists aren't read again within 6 hours
    api.calls = []
    result = await service.save_leaderboard_games(T0 + timedelta(hours=2), budget=6)
    assert result.saved == 0 and not any(kind == "game" for kind, _ in api.calls)


async def test_save_games_reads_lists_every_6_hours_and_new_players_next_run(
    db, games_repo
):
    api = FakeApi([v4("n0", 1)])
    service = await leaderboard(db, games_repo, api, names=("me",))
    await service.save_leaderboard_games(T0)
    assert list_reads(api) == 1
    await service.repo.save("new", "NA1", "Gold 1", 10)  # joins the leaderboard
    result = await service.save_leaderboard_games(T0 + timedelta(minutes=5))
    assert result.lists == 1 and list_reads(api) == 2  # only the new player's
    result = await service.save_leaderboard_games(T0 + timedelta(hours=6))
    assert result.lists == 2 and list_reads(api) == 4  # everyone, 6 hours on


async def test_save_games_waits_when_the_api_is_busy(db, games_repo):
    api = FakeApi(season_games(), fail={"game"})
    service = await leaderboard(db, games_repo, api)
    result = await service.save_leaderboard_games(T0, budget=10)
    assert result.rate_limited and (result.saved, result.left) == (0, 20)
    api.fail = {"list"}
    service = await leaderboard(db, games_repo, api)
    api.calls = []
    result = await service.save_leaderboard_games(T0, budget=10)
    assert result.rate_limited and not any(kind == "game" for kind, _ in api.calls)


async def test_a_busy_stored_list_is_retried_then_left_for_the_next_run(
    db, games_repo, monkeypatch
):
    from butterbot.features.valorant import service as service_module

    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(service_module.asyncio, "sleep", sleep)
    games = [v4("o0", 24 * 100)]
    api = FakeApi(games, listed=0, stored=[stored_match("o0", 24 * 100, 13, 5)])
    real = api.matches
    busy = [True, True, True]  # three 429s in a row

    async def matches(*args, **kwargs):
        if busy and busy.pop(0):
            raise RateLimited(30)
        return await real(*args, **kwargs)

    api.matches = matches
    service = await leaderboard(db, games_repo, api, names=("me",))
    result = await service.save_leaderboard_games(T0)
    assert result.rate_limited and result.saved == 0
    assert waits == [30, 30]  # waited twice, gave up on the third
    busy[:] = [True]  # one 429: waited out within the run
    result = await service.save_leaderboard_games(T0 + timedelta(minutes=5))
    assert (result.saved, result.rate_limited) == (1, False)
    assert waits == [30, 30, 30]


async def test_the_save_games_queue_is_kept_over_a_restart(db, games_repo):
    import json

    games = [v4(f"n{i}", 1 + i) for i in range(3)]
    api = FakeApi(games)
    api.missing = {"n2"}
    before = await leaderboard(db, games_repo, api, names=("me",))
    await before.save_leaderboard_games(T0, budget=1)
    kept = json.loads(json.dumps(before.lists_data()))  # through the file
    after = await leaderboard(db, games_repo, api, names=())
    assert after.load_lists(kept) == 3
    assert await after.queued() == 2  # n1 and n2, counted before any run
    reads = list_reads(api)
    result = await after.save_leaderboard_games(T0 + timedelta(hours=1), budget=5)
    assert (result.saved, result.left, result.lists) == (1, 0, 0)  # n1; n2 not served
    assert list_reads(api) == reads  # no list read again after the restart
    assert after.load_lists(None) == 0  # no file


def test_loading_says_which_games_it_reads():
    assert views.reading_list("week") == "Reading the match list for the last 7 days…"
    assert views.reading_list("all") == "Reading the match list for all stored matches…"
    assert views.period_phrase("session") == "the last 8 hours"


def test_save_games_goes_faster_through_a_big_backlog():
    from butterbot.features.valorant.service import (
        BACKLOG_AT,
        BACKLOG_GAMES,
        SAVE_GAMES,
        save_budget,
    )

    assert save_budget(None) == SAVE_GAMES  # the first run reads every list
    assert save_budget(6091) == BACKLOG_GAMES
    assert save_budget(BACKLOG_AT) == SAVE_GAMES  # back to normal
    assert save_budget(0) == SAVE_GAMES
