"""The API client (with a fake HTTP session), the players table and the refresh."""

import asyncio
from datetime import UTC, datetime

import pytest

from butterbot.features.valorant import api as api_module
from butterbot.features.valorant.api import (
    ApiUnavailable,
    HenrikClient,
    PlayerNotFound,
    RateLimited,
    ValorantNotConfigured,
)
from butterbot.features.valorant.repository import PlayerRepository
from butterbot.features.valorant.service import ValorantService


class FakeResponse:
    def __init__(self, status, body=None, headers=None):
        self.status = status
        self.body = body or {}
        self.headers = headers or {}

    async def json(self):
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    """Answers by URL path suffix; records every request."""

    def __init__(self, answers):
        self.answers = answers
        self.requests = []

    def get(self, url, headers=None):
        self.requests.append((url, headers))
        for suffix, answer in self.answers.items():
            if url.endswith(suffix):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return FakeResponse(404)

    async def close(self):
        pass


def mmr_body(rank="Gold 2", rr=40, account=None):
    data = {"current": {"tier": {"name": rank}, "rr": rr}}
    if account:
        data["account"] = account
    return {"data": data}


def client(answers, key="k"):
    session = FakeSession(answers)
    return HenrikClient(api_key=key, session=session), session


async def test_ok_response_is_cached():
    api, session = client({"/bob/1": FakeResponse(200, mmr_body())})
    assert (await api.mmr("bob", "1", "na")) == mmr_body()
    await api.mmr("BOB", "1", "na")
    assert len(session.requests) == 1
    assert session.requests[0][1] == {"Authorization": "k"}


async def test_a_fresh_read_asks_again_but_keeps_the_old_answer_for_outages():
    api, session = client({"/bob/1": FakeResponse(200, mmr_body(rr=40))})
    await api.mmr("bob", "1", "na")
    session.answers["/bob/1"] = FakeResponse(200, mmr_body(rr=55))
    assert (await api.mmr("bob", "1", "na", fresh=True)) == mmr_body(rr=55)
    assert len(session.requests) == 2
    session.answers["/bob/1"] = TimeoutError()  # the API goes down
    assert (await api.mmr("bob", "1", "na", fresh=True)) == mmr_body(rr=55)


async def test_concurrent_requests_share_one_call():
    api, session = client({"/bob/1": FakeResponse(200, mmr_body())})
    await asyncio.gather(*(api.mmr("bob", "1", "na") for _ in range(5)))
    assert len(session.requests) == 1


@pytest.mark.parametrize(
    "response, error",
    [
        (FakeResponse(404), PlayerNotFound),
        (FakeResponse(429, headers={"Retry-After": "7"}), RateLimited),
        (FakeResponse(500), ApiUnavailable),
        (TimeoutError(), ApiUnavailable),
    ],
)
async def test_errors(response, error):
    api, _ = client({"/bob/1": response})
    with pytest.raises(error):
        await api.mmr("bob", "1", "na")


async def test_rate_limit_reads_retry_after():
    api, _ = client({"/bob/1": FakeResponse(429, headers={"Retry-After": "7"})})
    with pytest.raises(RateLimited) as caught:
        await api.mmr("bob", "1", "na")
    assert caught.value.retry_after == 7


async def test_no_key_makes_no_request():
    api, session = client({}, key="")
    with pytest.raises(ValorantNotConfigured):
        await api.mmr("bob", "1", "na")
    assert session.requests == []


async def test_stale_cache_is_used_when_the_api_is_down(monkeypatch):
    api, session = client({"/bob/1": FakeResponse(200, mmr_body())})
    await api.mmr("bob", "1", "na")
    for key in list(api.cache._items):  # expire everything
        _, value = api.cache._items[key]
        api.cache._items[key] = (0, value)
    session.answers["/bob/1"] = TimeoutError()
    assert (await api.mmr("bob", "1", "na")) == mmr_body()


async def test_forget_drops_only_that_player():
    api, _ = client({"/bob/1": FakeResponse(200, mmr_body()),
                     "/abob/1": FakeResponse(200, mmr_body())})  # fmt: skip
    await api.mmr("bob", "1", "na")
    await api.mmr("abob", "1", "na")
    for who in ("bob", "abob"):  # account keys have no region
        api.cache._items[f"account:{who}:1"] = api.cache._items["mmr:na:abob:1"]
    api.forget("Bob", "1")
    assert list(api.cache._items) == ["mmr:na:abob:1", "account:abob:1"]


async def test_matches_by_id_keeps_ids_aligned():
    api, _ = client({"/match/x": FakeResponse(200, {"id": "x"}),
                     "/match/y": FakeResponse(500)})  # fmt: skip
    assert await api.matches_by_id(["x", None, "y", "x"]) == {
        "x": {"id": "x"},
        "y": None,
    }


# ---------------- Repository ----------------


@pytest.fixture
async def repo(db):
    return PlayerRepository(db)


async def test_repository_upsert_search_and_delete(repo):
    await repo.save("Bob", "NA1", "Gold 1", 10)
    await repo.save("bob", "na1", "Gold 2", 20)
    await repo.save("bobby", "2", "Iron 1", 5)
    rows = await repo.all()
    assert {(r["name"], r["tag"], r["rank"]) for r in rows} == {
        ("bob", "na1", "Gold 2"),
        ("bobby", "2", "Iron 1"),
    }
    assert await repo.search_names("BO") == ["bob", "bobby"]
    assert await repo.search_names("%") == []
    assert await repo.search_tags("bob", "n") == ["na1"]
    assert await repo.delete_many([("bob", "na1"), ("nobody", "x")]) == [("bob", "na1")]
    assert await repo.delete("bob", "na1") is False


# ---------------- Refresh ----------------


async def test_refresh_removes_only_players_the_api_does_not_know(repo, monkeypatch):
    for name in ("good", "gone", "flaky"):
        await repo.save(name, "1", "Iron 1", 0)
    api, _ = client({
        "/good/1": FakeResponse(200, mmr_body("Gold 3", 77)),
        "/gone/1": FakeResponse(404),
        "/flaky/1": FakeResponse(503),
    })  # fmt: skip
    later = datetime(2099, 1, 1, tzinfo=UTC)
    result = await ValorantService(api, repo).refresh(now=later)
    assert (result.updated, result.removed, result.kept) == (1, 1, 1)
    rows = {r["name"]: r for r in await repo.all()}
    assert set(rows) == {"good", "flaky"}
    assert (rows["good"]["rank"], rows["good"]["elo"]) == ("Gold 3", 77)


async def test_repository_keeps_the_puuid_and_drops_an_old_riot_id(repo):
    await repo.save("bob", "1", "Gold 1", 10, "p1")
    await repo.save("Bob", "1", "Gold 2", 20)  # puuid unknown this time: kept
    assert [(r["name"], r["puuid"]) for r in await repo.all()] == [("Bob", "p1")]
    await repo.save("Robert", "2", "Gold 3", 30, "p1")  # bob renamed
    assert [(r["name"], r["tag"], r["puuid"]) for r in await repo.all()] == [
        ("Robert", "2", "p1")
    ]


async def test_refresh_fills_in_a_missing_puuid_even_when_fresh(repo):
    await repo.save("bob", "1", "Iron 1", 0)
    api, _ = client({
        "/bob/1": FakeResponse(200, mmr_body(account={"name": "Bob", "tag": "1", "puuid": "p1"})),
    })  # fmt: skip
    result = await ValorantService(api, repo).refresh()
    assert result.updated == 1
    assert [(r["name"], r["puuid"]) for r in await repo.all()] == [("Bob", "p1")]


async def test_refresh_follows_a_renamed_player_by_puuid(repo):
    await repo.save("bob", "1", "Iron 1", 0, "p1")
    api, session = client({
        "/by-puuid/mmr/na/pc/p1": FakeResponse(
            200, mmr_body("Gold 3", 77, {"name": "Robert", "tag": "2", "puuid": "p1"})
        ),
    })  # fmt: skip
    later = datetime(2099, 1, 1, tzinfo=UTC)
    result = await ValorantService(api, repo).refresh(now=later)
    assert (result.updated, result.removed) == (1, 0)
    assert [(r["name"], r["tag"], r["rank"]) for r in await repo.all()] == [
        ("Robert", "2", "Gold 3")
    ]


async def test_refresh_skips_fresh_players(repo):
    await repo.save("fresh", "1", "Iron 1", 0, "p1")
    api, session = client({})
    result = await ValorantService(api, repo).refresh()
    assert result.skipped == 1 and session.requests == []


async def test_refresh_stops_when_rate_limited(repo, monkeypatch):
    monkeypatch.setattr("butterbot.features.valorant.service.REFRESH_BATCH", 1)
    for name in ("a", "b"):
        await repo.save(name, "1", "Iron 1", 0)
    api, session = client({"/1": FakeResponse(429)})
    result = await ValorantService(api, repo).refresh(
        now=datetime(2099, 1, 1, tzinfo=UTC)
    )
    assert result.rate_limited and len(session.requests) == 1
    assert len(await repo.all()) == 2


def test_api_module_has_no_import_time_side_effects():
    assert api_module.HenrikClient(api_key="").configured is False


async def test_quota_and_reset_come_from_the_headers():
    headers = {"x-ratelimit-remaining": "12", "x-ratelimit-reset": "40"}
    api, _ = client({"/bob/1": FakeResponse(200, mmr_body(), headers)})
    assert api.quota_left() is None
    await api.mmr("bob", "1", "na")
    assert api.quota_left() == 12
    api, _ = client({"/bob/1": FakeResponse(429, headers={"x-ratelimit-reset": "9"})})
    with pytest.raises(RateLimited) as caught:
        await api.mmr("bob", "1", "na")
    assert caught.value.retry_after == 9


async def test_a_lookup_refreshes_a_stale_rank_once(repo):
    """/valorant leaderboard name tag: a rank older than LOOKUP_FRESH is
    asked for again; a second lookup soon after uses the one just saved."""
    await repo.save("bob", "1", "Iron 1", 0, "p1")
    api, session = client({
        "/by-puuid/mmr/na/pc/p1": FakeResponse(
            200, mmr_body("Gold 3", 77, {"name": "Bob", "tag": "1", "puuid": "p1"})
        ),
    })  # fmt: skip
    service = ValorantService(api, repo)
    service._listed.add(("bob", "1"))  # lists read this round
    later = datetime(2099, 1, 1, tzinfo=UTC)
    assert await service.refresh_one("BOB", "1", now=later) == ("Bob", "1", True)
    assert [(r["rank"], r["elo"]) for r in await repo.all()] == [("Gold 3", 77)]
    assert ("bob", "1") not in service._listed  # their lists are read again
    asked = len(session.requests)
    assert await service.refresh_one("bob", "1") == ("bob", "1", False)  # fresh
    assert len(session.requests) == asked


async def test_a_lookup_keeps_the_rank_when_the_api_fails(repo):
    await repo.save("bob", "1", "Iron 1", 0, "p1")
    later = datetime(2099, 1, 1, tzinfo=UTC)
    for answer in (FakeResponse(429), FakeResponse(503), FakeResponse(404)):
        api, _ = client({"/p1": answer, "/bob/1": answer})
        assert await ValorantService(api, repo).refresh_one("bob", "1", now=later) == (
            "bob", "1", False
        )  # fmt: skip
    assert [(r["name"], r["rank"]) for r in await repo.all()] == [("bob", "Iron 1")]
    api, session = client({})
    assert await ValorantService(api, repo).refresh_one("zed", "9") == (
        "zed",
        "9",
        False,
    )
    assert session.requests == []  # not on the board: nothing asked


async def test_a_lookup_follows_a_rename(repo):
    await repo.save("bob", "1", "Iron 1", 0, "p1")
    api, _ = client({
        "/by-puuid/mmr/na/pc/p1": FakeResponse(
            200, mmr_body("Gold 3", 77, {"name": "Robert", "tag": "2", "puuid": "p1"})
        ),
    })  # fmt: skip
    later = datetime(2099, 1, 1, tzinfo=UTC)
    found = await ValorantService(api, repo).refresh_one("bob", "1", now=later)
    assert found == ("Robert", "2", True)
