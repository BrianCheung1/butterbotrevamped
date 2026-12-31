"""Nightly database backups posted to Discord: the snapshot, the post, the
size limit, and the Backups notification type."""

from contextlib import closing
from datetime import UTC, datetime
from types import SimpleNamespace

import discord
import pytest

from butterbot.core import cache
from butterbot.core.checks import is_owner_check
from butterbot.features.backups import repository, rules
from butterbot.features.backups.cog import KEY, Backups
from butterbot.features.backups.repository import snapshot
from butterbot.features.channels import rules as channel_rules
from butterbot.features.channels.repository import GuildSettingsRepository
from butterbot.features.channels.service import ChannelService
from butterbot.features.economy.repository import EconomyRepository
from tests.fakes import FakeChannel

NOW = datetime(2026, 12, 11, 4, 45, tzinfo=UTC)


@pytest.fixture(autouse=True)
def kept_counts(monkeypatch, tmp_path):
    """The last backup's counts go to a temporary folder, not database/cache."""
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)


async def test_a_snapshot_is_a_checked_gzipped_copy(db):
    economy = EconomyRepository(db)
    await economy.set_wallet(1, 500)
    await economy.set_wallet(2, 900)
    snap = await snapshot(db.connection, NOW)
    assert snap.players == 2 and snap.fits()
    assert snap.size < snap.raw_size  # compressed
    assert snap.filename() == "butterbot-2026-12-11-0445.db.gz"

    with closing(repository.unpack(snap.data)) as copy:  # a working database again
        balances = copy.execute("SELECT user_id, balance FROM users ORDER BY 1")
        assert balances.fetchall() == [(1, 500), (2, 900)]


async def test_a_snapshot_is_made_on_disk_and_cleaned_up(db, monkeypatch, tmp_path):
    """The copy goes to a temporary file, not memory (a 250 MB database copied
    into memory twice pushed the server into swap), and is gone afterwards."""
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(repository.tempfile, "tempdir", str(temp))
    connects = []
    real = repository.sqlite3.connect

    def connect(target, **kwargs):
        connects.append(str(target))
        return real(target, **kwargs)

    monkeypatch.setattr(repository.sqlite3, "connect", connect)
    await EconomyRepository(db).set_wallet(1, 500)
    snap = await snapshot(db.connection, NOW)
    assert ":memory:" not in connects and connects[0].startswith(str(temp))
    assert list(temp.iterdir()) == []  # the copy is deleted
    with closing(repository.unpack(snap.data)) as copy:
        assert copy.execute("SELECT balance FROM users").fetchall() == [(500,)]


def test_a_damaged_copy_is_refused():
    class Damaged:
        def execute(self, sql):
            return SimpleNamespace(fetchone=lambda: ("row 3 missing from index",))

    with pytest.raises(ValueError, match="integrity"):
        repository.pack(Damaged(), NOW, None)


def test_sizes_read_naturally():
    assert rules.size_text(480_000) == "480 KB"
    assert rules.size_text(2_500_000) == "2.5 MB"


@pytest.fixture
async def setup(db):
    repo = GuildSettingsRepository(db)
    channel = FakeChannel(50)
    bot = SimpleNamespace(
        database=db,
        channels=ChannelService(repo),
        get_channel=lambda channel_id: channel if channel_id == 50 else None,
        application_id=None,
    )
    await EconomyRepository(db).set_wallet(1, 500)
    return Backups(bot), repo, channel


async def test_nothing_is_made_without_a_backups_channel(setup):
    cog, _, channel = setup
    assert await cog.post_backup() == 0
    assert channel.sent == []


async def test_the_backup_is_posted_as_a_file(setup):
    cog, repo, channel = setup
    await repo.set(1, KEY, 50)
    assert await cog.post_backup() == 1
    [post] = channel.sent
    file: discord.File = post["file"]
    assert file.filename.endswith(".db.gz")
    with closing(repository.unpack(file.fp.read())) as restored:
        assert restored.execute("SELECT balance FROM users").fetchone() == (500,)
    fields = {f.name: f.value for f in post["embed"].fields}
    assert fields["👥 People"] == "1 player • 1 server"
    assert fields["💰 Money (wallets + banks)"] == "$500"
    assert fields["🎯 Valorant"] == "0 players • 0 games"
    assert fields["🧾 Money ledger"] == "1 entry"
    assert "Integrity" in fields["✅ Check"]
    assert "deploy/README.md" in post["embed"].footer.text


async def test_a_big_backup_is_posted_in_parts_that_join_back(setup, monkeypatch):
    cog, repo, channel = setup
    await repo.set(1, KEY, 50)
    monkeypatch.setattr(rules, "MAX_UPLOAD", 4000)
    assert await cog.post_backup() == 1
    posts = channel.sent
    assert len(posts) > 1  # one part per message
    names = [p["file"].filename for p in posts]
    assert names[0].endswith(".db.gz.001") and names[1].endswith(".db.gz.002")
    assert posts[0]["embed"].fields[-1].name == f"🧩 {len(posts)} parts"
    assert all(p.get("embed") is None for p in posts[1:])
    joined = b"".join(p["file"].fp.read() for p in posts)
    with closing(repository.unpack(joined)) as restored:
        assert restored.execute("SELECT balance FROM users").fetchone() == (500,)


def test_parts_cover_the_file_exactly(monkeypatch):
    monkeypatch.setattr(rules, "MAX_UPLOAD", 4)
    snap = rules.Snapshot(b"0123456789", 20, NOW)
    assert snap.part_count() == 3 and snap.fits()
    assert [d for _, d in snap.parts()] == [b"0123", b"4567", b"89"]
    assert snap.part_count(5) == 2
    monkeypatch.setattr(rules, "MAX_UPLOAD", 10)
    assert snap.parts() == [(snap.filename(), b"0123456789")]  # exactly one


async def test_a_backup_too_big_for_discord_warns_instead(setup, monkeypatch):
    cog, repo, channel = setup
    await repo.set(1, KEY, 50)
    monkeypatch.setattr(rules, "MAX_UPLOAD", 10)  # far more than MAX_PARTS
    assert await cog.post_backup() == 1
    [post] = channel.sent
    assert "file" not in post
    assert post["embed"].title == "⚠️ Backup too big to post"


async def test_a_failed_post_is_logged_and_skipped(setup, caplog):
    cog, repo, channel = setup
    await repo.set(1, KEY, 50)
    channel.fail = discord.Forbidden(SimpleNamespace(status=403, reason="no"), "no")
    assert await cog.post_backup() == 0
    assert "Couldn't post the backup" in caplog.text


def test_backup_now_is_owner_only_in_the_dev_server():
    command = Backups.backup
    assert is_owner_check in command.checks
    assert command._guild_ids == [1]  # DEV_GUILD_ID in tests


def test_the_backups_type_is_owner_only_and_needs_attach_files():
    kind = channel_rules.channel_type(KEY)
    assert kind.owner_only and kind.private and kind.needs_files
    assert kind not in channel_rules.visible_types(owner=False)
    perms = discord.Permissions(view_channel=True, send_messages=True, embed_links=True)
    assert channel_rules.missing_permissions(perms) == []
    assert channel_rules.missing_permissions(perms, files=True) == ["Attach Files"]


async def test_the_next_backup_shows_what_changed(setup):
    cog, repo, channel = setup
    await repo.set(1, KEY, 50)
    await cog.post_backup()
    first = {f.name: f.value for f in channel.sent[0]["embed"].fields}
    assert "(" not in first["👥 People"]  # nothing to compare with yet
    await EconomyRepository(cog.bot.database).set_wallet(2, 700)
    await cog.post_backup()
    embed = channel.sent[-1]["embed"]
    fields = {f.name: f.value for f in embed.fields}
    assert fields["👥 People"] == "2 players (+1) • 1 server"
    assert fields["💰 Money (wallets + banks)"] == "$1,200 (+$700)"
    assert "since the last backup" in embed.description


def test_a_change_reads_as_a_signed_number():
    assert rules.change("a", {"a": 50}, {"a": 8}) == " (+42)"
    assert rules.change("a", {"a": 5}, {"a": 8}) == " (-3)"
    assert rules.change("a", {"a": 5}, {"a": 5}) == ""
    assert rules.change("a", {"a": 5}, None) == ""
    assert rules.change("a", {"a": 5}, {"b": 1}) == ""


async def test_the_biggest_tables_are_listed(db):
    snap = await snapshot(db.connection, NOW)
    assert len(snap.largest) <= rules.LARGEST
    assert all(isinstance(t, str) and size > 0 for t, size in snap.largest)


async def test_parts_too_big_for_discord_go_again_smaller(setup, monkeypatch):
    """Discord refusing a part as too big (a server on the old 10 MB limit):
    the backup goes again in the old, smaller parts."""
    cog, repo, channel = setup
    await repo.set(1, KEY, 50)
    monkeypatch.setattr(rules, "MAX_UPLOAD", 100_000)
    monkeypatch.setattr(rules, "OLD_UPLOAD", 4000)
    sent = channel.send

    async def send(**kwargs):
        if len(kwargs["file"].fp.getvalue()) > 4000:
            raise discord.HTTPException(
                SimpleNamespace(status=413, reason="too big"), "too big"
            )
        return await sent(**kwargs)

    channel.send = send
    assert await cog.post_backup() == 1
    assert len(channel.sent) > 1  # all in the smaller parts
    joined = b"".join(p["file"].fp.read() for p in channel.sent)
    with closing(repository.unpack(joined)) as restored:
        assert restored.execute("SELECT balance FROM users").fetchone() == (500,)
