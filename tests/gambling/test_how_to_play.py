"""Rules pages and the first screens a new player sees."""

import random
from datetime import UTC, datetime

from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.gambling import rules
from butterbot.features.gambling.blackjack import BlackjackGame
from butterbot.features.gambling.repository import GamblingRepository
from butterbot.features.gambling.service import BlackjackTable, GamblingService
from butterbot.features.gambling.views import (
    BlackjackView,
    PlayAgainView,
    blackjack_rules_embed,
    roll_rules_embed,
)
from butterbot.features.heist.service import Heist
from butterbot.features.heist.views import lobby_items
from butterbot.features.info.help import GETTING_STARTED
from butterbot.features.stats.views import NEW_PLAYER, game_stats_embed
from tests.fakes import FakeInteraction, FakeUser, layout_text


def test_rules_pages_match_the_game():
    roll = roll_rules_embed().description
    assert f"{rules.ROLL_MIN}–{rules.ROLL_MAX}" in roll and "tie" in roll
    bj = blackjack_rules_embed().description
    assert "3:2" in bj and "soft 17" in bj and "half your bet" in bj


async def test_play_again_has_a_how_to_play_button(db):
    economy = EconomyRepository(db)
    service = GamblingService(GamblingRepository(db, economy), economy)

    async def play(*args): ...

    view = PlayAgainView(
        1, "roll", None, play, service, "Roll again", roll_rules_embed, bet=100
    )
    labels = [c.label for c in view.children]
    assert labels == ["Roll again", "Change bet", "How to play"]

    # Anyone can read the rules; only the player can play or change the bet.
    stranger = FakeInteraction(FakeUser(2))
    stranger.data["custom_id"] = view.rules.custom_id
    assert await view.interaction_check(stranger)
    stranger = FakeInteraction(FakeUser(2))
    stranger.data["custom_id"] = view.change.custom_id
    assert not await view.interaction_check(stranger)
    assert stranger.sent[0]["ephemeral"]


async def test_blackjack_rules_button_stays_usable(db):
    economy = EconomyRepository(db)
    service = GamblingService(GamblingRepository(db, economy), economy)
    deck = ["9", "5", "7", "6", "10", "8"]  # drawn from the end: no blackjacks
    table = BlackjackTable(1, 1, BlackjackGame(100, random.Random(1), deck))
    view = BlackjackView(table, service, lambda: None, lambda rnd, timed_out: None)
    view.redraw()
    _, moves, second = view.children  # the table, then two rows of buttons
    assert [c.label for c in moves.children] == ["Hit", "Stand", "Double down"]
    assert [c.label for c in second.children] == ["Split", "Fold", "How to play"]
    assert not second.children[2].disabled
    # Someone watching can read the rules too.
    stranger = FakeInteraction(FakeUser(2))
    stranger.data["custom_id"] = view.rules.custom_id
    assert await view.interaction_check(stranger)


def test_new_players_get_a_starting_point():
    assert game_stats_embed(FakeUser(), {}).description == NEW_PLAYER
    played = {"rolls_played": 1, "rolls_won": 1}
    assert game_stats_embed(FakeUser(), played).description is None
    assert "/daily" in GETTING_STARTED


def test_heist_lobby_explains_the_crew_bonus():
    lobby = layout_text(lobby_items(Heist(creator_id=1), datetime.now(UTC), False))
    assert "$1,000+" in lobby and "4%" in lobby
    assert "Nobody yet. Be the first!" in lobby
    underway = layout_text(lobby_items(Heist(creator_id=1), datetime.now(UTC), True))
    assert "Nobody joined." in underway and "Be the first" not in underway


async def test_steal_protected_list_explains_itself():
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from butterbot.features.steal.views import ProtectedScreen
    from tests.fakes import FakeInteraction, layout_text

    def drawn(rows) -> str:
        screen = ProtectedScreen(rows, FakeInteraction())
        screen.redraw()
        return layout_text(screen)

    empty = drawn([])
    assert "## 🛡️ Protected players\nNobody is protected right now." in empty
    assert "/steal user:" in empty and "Page" not in empty
    member = SimpleNamespace(mention="<@5>")
    page = drawn([(member, datetime.now(UTC))])
    assert "1. <@5> • safe <t:" in page


def test_every_game_calls_its_button_how_to_play():
    from butterbot.features.gambling.views import slots_rules_embed

    assert slots_rules_embed().title.endswith("How to play: Slots")
    assert "**Paytable**" in slots_rules_embed().description
