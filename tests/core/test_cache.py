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
