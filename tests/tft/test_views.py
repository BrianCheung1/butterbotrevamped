"""TFT rank emblems beside rank names."""

from butterbot.core import app_emojis
from butterbot.core.places import placed
from butterbot.features.tft import icons, views


def test_rank_emblems_by_tier_once_loaded(monkeypatch):
    assert icons.rank("Gold II") == ""  # not loaded: the name reads alone
    monkeypatch.setitem(app_emojis._found, "tft_gold", "<:tft_gold:1>")
    monkeypatch.setitem(app_emojis._found, "tft_master", "<:tft_master:2>")
    assert icons.rank("Gold II") == "<:tft_gold:1>"
    assert icons.rank("Master") == "<:tft_master:2>"
    assert icons.rank(None) == "" and icons.rank("") == ""


def test_the_board_and_a_lookup_show_the_emblem(monkeypatch):
    monkeypatch.setitem(app_emojis._found, "tft_gold", "<:tft_gold:1>")
    row = {"name": "me", "tag": "NA1", "rank": "Gold II", "lp": 42, "rank_score": 1}
    [row] = placed([row], lambda r: r["lp"])
    assert views.board_lines([row], 0).splitlines()[1] == (
        "<:tft_gold:1> `1  me#NA1  Gold II  42` 🥇"
    )
    card = views.placement_card(row, 1, 4)
    assert "<:tft_gold:1> **Gold II** • 42 LP" in "\n".join(
        getattr(i, "content", "") for i in card.walk_children()
    )
