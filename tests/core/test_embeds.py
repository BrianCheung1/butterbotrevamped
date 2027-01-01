"""The shared embed style and the economy result embeds built from it."""

import random
from datetime import UTC, datetime, timedelta

from butterbot.core import embeds
from butterbot.core.embeds import Color
from butterbot.features.economy.repository import BankAccount
from butterbot.features.economy.service import DailyClaim
from butterbot.features.economy.views import bank_card, daily_embed, give_embed
from butterbot.features.heist.service import Heist, HeistResult
from butterbot.features.heist.views import lobby_items, results_card
from butterbot.features.steal.repository import StealOutcome
from butterbot.features.steal.views import steal_embed
from tests.fakes import FakeUser, facts, layout_text


def fields(embed):
    return {f.name: f.value for f in embed.fields}


# ---------------- Formatting ----------------


def test_money_is_exact_with_commas():
    assert embeds.money(1234567) == "$1,234,567"
    assert embeds.money(0) == "$0"
    assert embeds.money(-50) == "-$50"


def test_signed_shows_the_direction():
    assert embeds.signed(500) == "+$500"
    assert embeds.signed(-1500) == "−$1,500"
    assert embeds.signed(0) == "±$0"


def test_progress_bar_edges():
    assert embeds.progress_bar(0, 100) == "▱▱▱▱▱▱▱▱▱▱ 0%"
    assert embeds.progress_bar(40, 100) == "▰▰▰▰▱▱▱▱▱▱ 40%"
    assert embeds.progress_bar(100, 100) == "▰▰▰▰▰▰▰▰▰▰ 100%"
    assert embeds.progress_bar(250, 100) == "▰▰▰▰▰▰▰▰▰▰ 100%"
    assert embeds.progress_bar(5, 0) == "▰▰▰▰▰▰▰▰▰▰ 100%"


def test_add_balance_shows_changes_and_capacity():
    embed = embeds.add_balance(
        embeds.make("x"),
        wallet=900,
        before=1000,
        bank=600,
        bank_cap=1000,
        bank_before=500,
    )
    values = facts(embed)
    assert values["💰 Wallet"] == "**$900** (−$100)"
    assert values["🏦 Bank"] == "**$600** / $1,000 (+$100)"  # no bar under it
    assert "▰" not in embed.description and not embed.fields


def test_error_embed_drops_a_duplicate_cross():
    embed = embeds.error_embed("❌ Bet must be more than 0.")
    assert embed.description == "Bet must be more than 0."
    assert embed.color == Color.FAILURE


# ---------------- Economy results ----------------


def test_deposit_shows_both_balances_before_and_after():
    text = layout_text(
        [bank_card(FakeUser(), 300, BankAccount(700, 1000, 2), change=200)]
    )
    assert "**💰 Wallet** **$300** (−$200)" in text
    assert "**🏦 Bank (Level 2)** **$700** / $1,000 (+$200)" in text


def test_give_shows_both_wallets():
    embed = give_embed(FakeUser(1), FakeUser(2, "bob"), 50, 450, 150)
    values = facts(embed)
    assert embed.author.name is None and embed.timestamp is None  # Discord shows both
    assert values["💰 Your wallet"] == "**$450** (−$50)"
    assert values["💰 bob's wallet"] == "**$150** (+$50)"


def test_daily_shows_next_claim_and_reset_warning():
    next_claim = datetime(2026, 12, 10, tzinfo=UTC)
    claim = DailyClaim(1000, 0, 1, 5000, True, next_claim)
    embed = daily_embed(FakeUser(), claim)
    values = facts(embed)
    assert "Total  $1,000" in embed.description  # the reward table
    assert f"<t:{int(next_claim.timestamp())}:R>" in values["⏳ Next claim"]
    assert embed.color == Color.WARNING
    assert "streak started over" in embed.footer.text


def test_steal_shows_both_wallets_and_cooldowns():
    now = datetime(2026, 12, 9, tzinfo=UTC)
    outcome = StealOutcome(
        True,
        100,
        1000,
        2000,
        0.5,
        now + timedelta(hours=1),
        now + timedelta(hours=3),
    )
    embed = steal_embed(FakeUser(1), FakeUser(2, "bob"), outcome)
    values = facts(embed)
    assert values["💰 Your wallet"] == "**$1,100** (+$100)"
    assert values["💰 bob's wallet"] == "**$1,900** (−$100)"
    assert values["🎯 Odds"] == "**50%**"
    assert "⏳ Steal again" in values
    assert embed.color == Color.SUCCESS


def test_failed_steal_moves_money_the_other_way():
    outcome = StealOutcome(False, 100, 1000, 2000, 0.5)
    assert (outcome.thief_after, outcome.target_after) == (900, 2100)


def test_heist_lobby_lists_the_crew_and_pot():
    heist = Heist(creator_id=1)
    heist.bets = {1: (10, 500), 2: (11, 250)}
    text = layout_text(lobby_items(heist, datetime(2026, 12, 9, tzinfo=UTC), False))
    assert "**👥 Crew (2)**\n<@1> • $500\n<@2> • $250" in text
    assert "Pot **$750**" in text


def test_heist_results_split_winners_and_losers():
    results = [HeistResult(1, 500, True), HeistResult(2, 250, False)]
    text = layout_text(results_card(results, random.Random(0)))
    escaped, caught = text.index("Escaped (1)"), text.index("Caught (1)")
    assert (
        escaped < text.index("<@1> **+$500**") < caught < text.index("<@2> **−$250**")
    )
    assert text.endswith("-# Paid out $500 • Lost $250")


def test_clip_fits_a_field():
    assert embeds.clip("short") == "short"
    clipped = embeds.clip("x" * 2000)
    assert len(clipped) == 1024 and clipped.endswith("…")


def test_help_groups_commands_by_feature():
    from butterbot.features.info.help import category_of

    class Cmd:
        def __init__(self, module):
            self.binding = type("Cog", (), {"__module__": module})()

    assert category_of(Cmd("butterbot.features.economy.cog")) == "economy"
    assert category_of(Cmd("butterbot.features.movies.cog")) == "movies"
    assert category_of(Cmd("somewhere.else")) == "other"


def test_when_adds_the_date_only_when_it_is_over_a_day_away():
    now = datetime(2026, 1, 1, 12, tzinfo=UTC)
    soon = now + timedelta(hours=5)
    later = now + timedelta(days=3)
    stamp = int(soon.timestamp())
    assert embeds.when(soon, now) == f"<t:{stamp}:R> (<t:{stamp}:t>)"
    assert embeds.when(later, now).endswith(f"(<t:{int(later.timestamp())}:f>)")


def test_next_midnight_is_the_next_utc_day():
    now = datetime(2026, 1, 1, 23, 59, tzinfo=UTC)
    assert embeds.next_midnight(now) == datetime(2026, 1, 2, tzinfo=UTC)
    stamp = int(datetime(2026, 1, 2, tzinfo=UTC).timestamp())
    assert embeds.nightly(now) == f"every night at <t:{stamp}:t>"


def test_pill_boxes_a_value():
    assert embeds.pill("83 RR") == "`83 RR`"
    assert embeds.pill("a`b") == "`a'b`"  # a backtick would end the box


def test_table_lines_up_columns():
    text = embeds.table([["Map", "Games"], ["Lotus", "65"], ["Bind", "7"]], right={1})
    assert text == "```\nMap    Games\nLotus     65\nBind       7\n```"


def test_table_colours_rows_only_when_asked():
    text = embeds.table([["W", "Ascent"], ["L", "Bind"]], colors=["green", None])
    assert text.startswith("```ansi\n\u001b[32mW  Ascent\u001b[0m\nL  Bind")
    assert embeds.table([["a"]], colors=[None]).startswith("```\n")  # plain


def test_a_wide_table_closes_its_gaps_to_fit_a_thread():
    wide = [
        ["Clutches", "12/30", "Defense", "100%"],
        ["First bloods", "1", "KAST", "5"],
    ]
    assert len("First bloods  12/30  Defense  100%") > embeds.TABLE_WIDTH
    lines = embeds.table(wide).splitlines()[1:-1]
    assert lines[0] == "Clutches     12/30 Defense 100%"  # one space apart


def test_icon_rows_line_up_boxes_after_their_icons():
    text = embeds.icon_rows(
        [["Agent", "Games"], ["Jett", "12"], ["Sova", "3"]],
        ["🧑‍🚀", "<:jett:1>", ""],
        right={1},
        after=["", "π", ""],
    )
    assert text.splitlines() == [
        "🧑‍🚀 `Agent  Games`",
        "<:jett:1> `Jett      12` π",
        "❔ `Sova       3`",  # no icon yet: one as wide, so the rows line up
    ]


def test_icon_rows_past_the_limit_say_how_many_more():
    rows = [["x" * 20]] * 10
    text = embeds.icon_rows(rows, ["❔"] * 10, limit=100)
    assert text.splitlines()[-1].startswith("-# +") and len(text) <= 100


def test_a_full_leaderboard_row_fits_a_thread():
    text = embeds.board_rows(
        [(10, "meowmeowmeowmeow#purr", "Platinum II", "100")], ["<:r:1>"], "LP"
    )
    line = text.splitlines()[1]
    assert line == "<:r:1> `10  Plat II  100` meowmeowmeowmeow#purr"  # never cut
    assert text.splitlines()[0].endswith("` Player")


def test_ranks_are_cut_short_for_a_board_box():
    assert embeds.short_rank("Ascendant 2") == "Asc 2"
    assert embeds.short_rank("Platinum II") == "Plat II"
    assert embeds.short_rank("Radiant") == "Radiant"
    assert embeds.player_name("b_o_b#NA1") == "b\\_o\\_b#NA1"  # no italics
