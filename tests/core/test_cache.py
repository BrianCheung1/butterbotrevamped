from butterbot.core.cache import TTLCache


def test_ttl_cache_drops_oldest_and_expires():
    now = [0.0]
    cache = TTLCache(size=2, clock=lambda: now[0])
    cache.set("a", 1, ttl=10)
    cache.set("b", 2, ttl=10)
    cache.set("c", 3, ttl=10)
    assert cache.get("a") is None and len(cache) == 2
    now[0] = 11
    assert cache.get("b") is None
    assert cache.get("b", allow_stale=True) == 2


def test_old_fallbacks_are_freed_after_stale_for():
    now = [0.0]
    cache = TTLCache(clock=lambda: now[0], stale_for=60)
    cache.set("big", "years of games", ttl=10)
    now[0] = 50  # expired, still a fallback
    cache.set("x", 1, ttl=10)
    assert cache.get("big", allow_stale=True) == "years of games"
    now[0] = 71  # 61 s past expiry: freed on the next set
    cache.set("y", 2, ttl=10)
    assert cache.get("big", allow_stale=True) is None and len(cache) == 2


def test_a_cache_waits_out_a_restart(tmp_path, monkeypatch):
    from butterbot.core import cache as cache_module

    now = [100.0]
    before = TTLCache(clock=lambda: now[0])
    before.set("mmr:na:bob:na1", {"elo": 40}, 300)
    before.set("match:abc", {"big": True}, 3600)
    before.set("old", 1, 10)
    now[0] = 150.0  # "old" has expired
    path = tmp_path / "valorant.json"
    assert before.save(path, keep=lambda key: not key.startswith("match:")) == 1

    wall = [cache_module.time.time()]
    monkeypatch.setattr(cache_module.time, "time", lambda: wall[0] + 60)  # 1 min down
    after = TTLCache(clock=lambda: 0.0)
    assert after.load(path) == 1
    assert after.get("mmr:na:bob:na1") == {"elo": 40}
    assert after.get("match:abc") is None  # matches are in the database already
    assert after.load(tmp_path / "missing.json") == 0  # a first start


async def test_worked_out_data_is_kept_over_a_restart(tmp_path, monkeypatch):
    from butterbot.core import cache as cache_module

    monkeypatch.setattr(cache_module, "CACHE_DIR", tmp_path)
    assert await cache_module.kept("pied") is None  # a first start
    await cache_module.keep("pied", {"games": {"a": [1, 2]}})
    assert await cache_module.kept("pied") == {"games": {"a": [1, 2]}}
    (tmp_path / "pied.json").write_text("{broken")
    assert await cache_module.kept("pied") is None
