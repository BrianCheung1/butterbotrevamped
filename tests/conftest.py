import os
import sys
from pathlib import Path

# Some modules read these at import time; give them harmless values for tests.
os.environ.setdefault("DEV_GUILD_ID", "1")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(
    ROOT
)  # cog discovery reads butterbot/features relative to the working directory


import shutil  # noqa: E402
import sqlite3  # noqa: E402

import aiosqlite  # noqa: E402
import pytest  # noqa: E402

from butterbot.core.database import DatabaseManager  # noqa: E402


@pytest.fixture(scope="session")
def schema_db(tmp_path_factory) -> Path:
    """schema.sql built once per run. Building it writes each table to disk
    separately, which was most of the suite's time when done per test."""
    path = tmp_path_factory.mktemp("schema") / "schema.db"
    conn = sqlite3.connect(path)
    conn.executescript((ROOT / "database" / "schema.sql").read_text("utf-8"))
    conn.close()
    return path


@pytest.fixture
async def db(tmp_path, schema_db):
    """A DatabaseManager over a fresh copy of the schema database."""
    path = tmp_path / "test.db"
    shutil.copyfile(schema_db, path)
    conn = await aiosqlite.connect(path)
    manager = DatabaseManager(connection=conn)
    yield manager
    await conn.close()


@pytest.fixture(autouse=True)
def default_panel_errors():
    """A test that loads CommandEvents doesn't leave its panel error handler on."""
    import discord

    defaults = (discord.ui.view.BaseView.on_error, discord.ui.Modal.on_error)
    yield
    discord.ui.view.BaseView.on_error, discord.ui.Modal.on_error = defaults


@pytest.fixture(autouse=True)
def fresh_panels():
    """Each test starts with no open panels and the usual limit."""
    from butterbot.core.layout import PRIVATE
    from butterbot.core.views import PANEL_LIMIT, PANELS

    PANELS.clear()
    PRIVATE.clear()
    PANELS.limit = PANEL_LIMIT
    yield
    PANELS.clear()
    PRIVATE.clear()
