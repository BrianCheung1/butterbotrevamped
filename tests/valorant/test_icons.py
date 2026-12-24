"""Valorant's agent, rank and gun emojis beside their names."""

import re
from pathlib import Path

import pytest

from butterbot.core import app_emojis
from butterbot.features.valorant import icons, rules, views
from tests.fakes import layout_text
from tests.valorant.test_screens import stats_report

EMOJIS = Path(icons.__file__).with_name("emojis")


@pytest.fixture
def loaded(monkeypatch):
    found = {
        p.stem: f"<:{p.stem}:{10**17 + i}>"
        for i, p in enumerate(sorted(EMOJIS.glob("*.png")), 1)
    }
    monkeypatch.setattr(app_emojis, "_found", found)
    return found


def test_every_image_can_be_a_discord_emoji():
    files = sorted(EMOJIS.glob("*.png"))
    assert len(files) > 70
    for path in files:
        assert re.fullmatch(r"[a-z0-9_]{2,32}", path.stem), path.name
        assert path.stat().st_size < 256 * 1024, path.name  # Discord's limit


def test_names_find_their_emoji(loaded):
    assert icons.agent("KAY/O") == loaded["agent_kayo"]
    assert icons.gun("Vandal") == loaded["gun_vandal"]
    assert icons.rank("Diamond 2") == loaded["rank_19"]  # the API's tier number
    assert icons.rank("Iron 1") == loaded["rank_3"]
    assert icons.rank("Radiant") == loaded["rank_27"]
    assert icons.rank("Unrated") == loaded["rank_0"]
    assert icons.rank("Nonsense") == icons.agent("Nobody") == ""


def test_every_rank_has_a_badge(loaded):
    for name in rules.RANK_ORDER:
        assert icons.rank(name.title()), name


def test_cards_show_names_alone_until_the_emojis_load(monkeypatch):
    monkeypatch.setattr(app_emojis, "_found", {})
    lines = views.board_lines(
        [{"name": "BoB", "tag": "NA1", "rank": "Gold 3", "elo": 40}], 0
    )
    assert lines.splitlines()[1] == "❔ `1  BoB#NA1  Gold 3  40` 🥇"  # ❔ until loaded


async def test_cards_show_agents_ranks_and_guns(loaded):
    lines = views.board_lines(
        [{"name": "BoB", "tag": "NA1", "rank": "Gold 3", "elo": 40}], 0
    )
    assert lines.splitlines()[1] == f"{loaded['rank_14']} `1  BoB#NA1  Gold 3  40` 🥇"
    report = await stats_report()
    row, front, _ = views._match_row(report.matches[0], report)
    assert front == f"✅{loaded['agent_jett']}"  # the face in front of the row
    assert "Jett" in views._match_option(report.matches[0])[0]  # menus: the label
    screen = views.StatsScreen(report, owner_id=1)
    screen.tab = "agents"
    screen.redraw()
    assert f"{loaded['agent_jett']} **Jett** • 20 games" in layout_text(screen)
