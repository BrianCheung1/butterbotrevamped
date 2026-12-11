"""Saved messages and the recent-message cache."""

from datetime import UTC, datetime
from types import SimpleNamespace

from butterbot.features.logs import views
from butterbot.features.logs.cache import CachedMessage, MessageCache
from butterbot.features.logs.repository import MessageLogRepository

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


async def test_message_saved_edited_then_deleted(db):
    repo = MessageLogRepository(db)
    await repo.save(1, 2, 3, 4, "hello", ["a.png"], NOW)
    await repo.edited(1, "hello", "hello!", NOW)
    await repo.deleted(1, NOW)
    row = await repo.get(1)
    assert row["content"] == "hello!"
    assert (row["edited_before"], row["edited_after"]) == ("hello", "hello!")
    assert row["deleted_at"] == "2026-01-01T12:00:00"
    assert row["created_at"] == "2026-01-01T12:00:00"


async def test_saving_twice_keeps_the_first(db):
    repo = MessageLogRepository(db)
    await repo.save(1, 2, 3, 4, "first", [], NOW)
    await repo.save(1, 2, 3, 4, "second", [], NOW)
    assert (await repo.get(1))["content"] == "first"


def test_cache_drops_the_oldest():
    cache = MessageCache(limit=2)
    for i in range(3):
        cache.add(i, CachedMessage(str(i), []))
    assert len(cache) == 2
    assert cache.get(0) is None
    cache.edit(1, "edited")
    assert cache.pop(1).content == "edited"
    assert cache.pop(1) is None


def _message(content):
    user = SimpleNamespace(
        mention="@u", id=9, display_name="u", display_avatar=SimpleNamespace(url="")
    )
    return SimpleNamespace(
        author=user,
        channel=SimpleNamespace(mention="#c"),
        content=content,
        jump_url="https://discord.com/x",
        id=1,
    )


def test_edit_and_delete_embeds_clip_long_content():
    long = "x" * 5000
    edited = views.message_edited(_message(long), _message(long))
    deleted = views.message_deleted(_message(long), long, ["https://a/b.png"])
    for embed in (edited, deleted):
        assert len(embed) <= 6000
        assert all(len(f.value) <= 1024 for f in embed.fields)


async def test_messages_older_than_the_cutoff_are_forgotten(db):
    repo = MessageLogRepository(db)
    await repo.save(1, 2, 3, 4, "old", [], datetime(2025, 11, 1, tzinfo=UTC))
    await repo.save(2, 2, 3, 4, "new", [], NOW)
    assert await repo.prune(datetime(2025, 12, 2, tzinfo=UTC)) == 1
    assert await repo.get(1) is None and await repo.get(2) is not None
