import os
import sys
from pathlib import Path

# Some modules read these at import time; give them harmless values for tests.
os.environ.setdefault("DEV_GUILD_ID", "1")
os.environ.setdefault("OWNER_ID", "1")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(
    ROOT
)  # cog discovery reads butterbot/features relative to the working directory


import aiosqlite  # noqa: E402
import pytest  # noqa: E402

from butterbot.core.database import DatabaseManager  # noqa: E402


@pytest.fixture
async def db(tmp_path):
    """A DatabaseManager over a fresh database built from schema.sql."""
    conn = await aiosqlite.connect(tmp_path / "test.db")
    await conn.executescript((ROOT / "database" / "schema.sql").read_text("utf-8"))
    await conn.commit()
    manager = DatabaseManager(connection=conn)
    yield manager
    await conn.close()
