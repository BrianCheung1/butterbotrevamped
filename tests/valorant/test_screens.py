"""Periods, the new totals, and the /valorant screens built from saved payloads."""

from datetime import timedelta

import discord
import pytest

from butterbot.core import app_emojis, embeds
from butterbot.features.valorant import rules, views
from butterbot.features.valorant.api import RateLimited
from butterbot.features.valorant.service import (
    MMRReport,
    NoMatches,
    PiBoard,
    ValorantService,
)
from tests.fakes import items, layout_text, page_parts
from tests.valorant.test_rules import NOW, iso, stored_match
from tests.valorant.test_tabs import controls


def match(match_id, hours_ago, red=13, blue=5, agent="Jett", damage=3000, **kw):
    m = stored_match(match_id, hours_ago, red, blue, **kw)
    m["stats"]["character"] = {"name": agent}
    m["stats"]["damage"] = {"made": damage, "received": 2000}
    return m


MMR = {
    "data": {
        "account": {"name": "BoB", "tag": "NA1", "puuid": "me"},
        "current": {"tier": {"id": 14, "name": "Gold 3"}, "rr": 40},
    }
}

DETAIL = {
    "data": {
        "metadata": {"map": "Ascent", "mode": "Competitive"},
        "teams": {"red": {"rounds_won": 13}, "blue": {"rounds_won": 5}},
        "players": {
            "all_players": [
                {"puuid": "me", "name": "BoB", "tag": "NA1", "team": "Red",
                 "stats": {"score": 5000, "kills": 20}},
                {"puuid": "you", "name": "Al", "tag": "1", "team": "Blue",
                 "stats": {"score": 3000}},
            ]
        },
        "rounds": [],
    }
}  # fmt: skip


# ---------------- Rules ----------------


def test_periods_and_labels():
    assert rules.period_hours("week") == 168
    assert rules.period_hours("act") is None
    assert rules.period_label("all") == "All stored matches"
    assert set(rules.MMR_PERIODS) == {"session", "day", "week", "month"}
    assert rules.DEFAULT_MMR_PERIOD == "session" and rules.period_hours("session") == 8


@pytest.mark.parametrize(
    "code, label",
    [("e9a2", "Episode 9 Act 2"), ("E10A1", "V25 Act 1"), ("e11a6", "V26 Act 6"),
     ("x", "x"),
     (None, "")],
)  # fmt: skip
def test_act_label(code, label):
    assert rules.act_label(code) == label


def test_select_period():
    matches = [
        match("a", 1, season="e9a3"),
        match("b", 30, season="e9a3"),
        match("c", 200, season="e9a2"),
        match("d", 2, mode="Unrated"),
    ]
    day, season = rules.select_period(matches, "day", NOW)
    assert [m["meta"]["id"] for m in day] == ["a"] and season is None
    act, season = rules.select_period(matches, "act", NOW)
    assert [m["meta"]["id"] for m in act] == ["a", "b"] and season == "e9a3"
    everything, _ = rules.select_period(matches, "all", NOW)
    assert len(everything) == 3  # Competitive only


def test_totals_adr_and_agents_most_played_first():
    matches = [
        match("a", 1, agent="Jett", damage=2700),  # 18 rounds
        match("b", 2, agent="Jett", red=5, blue=13, damage=1800),
        match("c", 3, agent="Sova", damage=3600),
    ]
    t = rules.totals(matches)
    assert t.adr == pytest.approx((2700 + 1800 + 3600) / 54)
    agents = {
        k: rules.totals(v) for k, v in rules.group(matches, rules.agent_of).items()
    }
    assert list(agents) == ["Jett", "Sova"]
    assert (agents["Jett"].matches, agents["Jett"].win_rate) == (2, 50.0)


def test_rank_tier_account_name_and_icon():
    rank = rules.parse_rank(MMR)
    assert rank.tier == 14
    assert rules.account_name(MMR) == ("BoB", "NA1")
    assert rules.account_name(None) is None
    assert "/14/" in rules.rank_icon(14)
    assert rules.rank_icon(None) is None
    assert rules.tracker_link("Bo B", "NA1").endswith("/Bo%20B%23NA1/overview")


def test_saved_at():
    assert rules.saved_at("2026-01-10 12:00:00") == NOW
    assert rules.saved_at(None) is None
    assert rules.saved_at("garbage") is None


# ---------------- Service ----------------


class FakeApi:
    def __init__(self, matches, mmr=MMR, details=None):
        self._matches, self._mmr = matches, mmr
        self.details = details

    async def account(self, name, tag):
        return {"data": {"puuid": "p1", "region": "na"}}

    async def matches(self, name, tag, region, puuid=None, fresh=False, keep=True):
        return {"data": self._matches}

    async def mmr(self, name, tag, region, puuid=None, fresh=False):
        if isinstance(self._mmr, Exception):
            raise self._mmr
        return self._mmr

    async def matches_by_id(self, ids):
        if isinstance(self.details, Exception):
            raise self.details
        return {i: DETAIL for i in ids} if self.details is None else self.details


def service(api) -> ValorantService:
    return ValorantService(api, repo=None)


async def test_stats_counts_every_match_in_the_act_and_uses_the_real_name():
    matches = [match(f"m{i}", i + 1) for i in range(40)]
    report = await service(FakeApi(matches)).stats("bob", "na1", "na", "act", NOW)
    assert (report.name, report.tag) == ("BoB", "NA1")
    assert report.totals.matches == 40
    assert len(report.details) == 15  # details only for the latest 15
    assert report.rank.tier == 14


async def test_stats_still_works_when_details_are_rate_limited():
    api = FakeApi([match("a", 1)], details=RateLimited(30))
    report = await service(api).stats("bob", "na1", "na", "act", NOW)
    assert report.details_skipped and report.totals.matches == 1


async def test_stats_without_rank_data_keeps_the_typed_name():
    api = FakeApi([match("a", 1)], mmr=RateLimited(30))
    report = await service(api).stats("bob", "na1", "na", "act", NOW)
    assert (report.name, report.rank) == ("bob", None)


async def test_stats_with_nothing_in_the_period():
    api = FakeApi([match("a", 100)])
    with pytest.raises(NoMatches):
        await service(api).stats("bob", "na1", "na", "day", NOW)


# ---------------- Screens ----------------


async def stats_report(n=20, **api_kw):
    matches = [match(f"m{i}", i + 1) for i in range(n)]
    return await service(FakeApi(matches, **api_kw)).stats(
        "bob", "na1", "na", "act", NOW
    )


async def test_overview_shows_act_adr_agents_and_rank_icon():
    report = await stats_report()
    page = views.stats_overview(report)
    assert page.name == "Overview • Episode 9 Act 3"
    assert "Gold 3" in page.headline
    parts = page_parts(page)
    assert "ADR" in parts["📈 Numbers"]
    assert any("Jett" in v for v in parts.values())
    assert "latest 15" in page.footnote
    view = views.StatsScreen(report, owner_id=1)
    view.redraw()
    [top] = [c for c in items(view) if isinstance(c, discord.ui.Section)]
    assert top.accessory.media.url == rules.rank_icon(14)
    assert top.accessory.description == "Gold 3 emblem"
    assert "## 📊 BoB#NA1\n-# Overview • Episode 9 Act 3\n" in layout_text(view)


async def test_overview_and_matches_mark_pi_games():
    report = await stats_report()

    def card() -> str:
        return layout_text(views.stats_overview(report).body)

    assert "π" not in card()  # no round logs: it can't say
    report.totals.log_games, report.totals.log = 2, {"pi": 1}
    # Its own line, right under the numbers.
    assert "```\n**π Games pied** • **1** • 50.0% chance to pi\n**📅 Last 10" in card()

    game = {**report.matches[0]}
    game["stats"] = {**game["stats"], "log": {"pi": 1}}
    assert views._match_row(game, report)[2] == "**π**"  # behind the row
    assert views._match_option(game)[1].endswith(" • π")
    assert views._match_row(report.matches[1], report)[2] == ""


async def test_pi_games_use_the_bots_emoji_once_loaded(monkeypatch):
    monkeypatch.setitem(app_emojis._found, "pi", "<:pi:123>")
    report = await stats_report()
    report.totals.log_games, report.totals.log = 2, {"pi": 1}
    card = layout_text(views.stats_overview(report).body)
    assert "**<:pi:123> Games pied** • **1** • 50.0% chance to pi" in card
    game = {**report.matches[0]}
    game["stats"] = {**game["stats"], "log": {"pi": 1}}
    assert views._match_row(game, report)[2] == "<:pi:123>"
    assert "π hit 3/14" in views.match_pages(report)[0].footnote
    assert views._match_option(game)[1].endswith(" • π")  # menus show no emojis


async def test_overview_notes_skipped_details():
    report = await stats_report(details=RateLimited(30))
    page = views.stats_overview(report)
    assert "busy" in page.footnote
    assert "First bloods" not in layout_text(page.body)


async def test_stats_view_tabs_and_match_pages():
    report = await stats_report(20)
    view = views.StatsScreen(report, owner_id=1)
    labels = [c.label for c in controls(view)]
    # No Weapons tab: these stored matches have no round data.
    assert labels == [
        "Overview",
        "Playstyle",
        "Maps",
        "Agents",
        "Matches",
        "Last game",
        "Tracker.gg",
    ]
    assert controls(view)[6].style is discord.ButtonStyle.link
    assert len(view.matches) == 3  # 20 matches, 8 a page
    view.tab = "matches"
    view.redraw()
    assert [c.label for c in controls(view)][-2:] == ["Previous", "Next"]
    assert view.current() is view.matches[0]
    view.tab = "last"
    view.redraw()
    assert "## Victory 13-5\nAscent • Competitive" in layout_text(view)


def mmr_report(changes, refund=False, period="week"):
    history = []
    elo = 1400
    for i, change in enumerate(reversed(changes)):  # oldest first
        elo += change
        row = {"match_id": str(i), "date": iso(len(changes) - i), "elo": elo,
               "last_change": change, "tier": {"name": "Gold 3"}}  # fmt: skip
        if refund and i == 0:
            row["refunded_rr"] = 5
        history.insert(0, row)
    history.append({"match_id": "old", "date": iso(500), "elo": 1400,
                    "last_change": 0, "tier": {"name": "Gold 2"}})  # fmt: skip
    summary = rules.summarize_mmr(history, NOW - timedelta(hours=168))

    return MMRReport("BoB", "NA1", period, rules.parse_rank(MMR), summary, history)


def mmr_text(report, chart=True) -> str:
    return layout_text(
        views.mmr_items(report, report.period, report.summary, NOW, chart)
    )


def test_mmr_card_trend_and_legend():
    text = mmr_text(mmr_report([20, -10, 15]))
    assert "• Last 7 days" in text
    assert "per win `+18 RR` • per loss `-10 RR`" in text
    assert ":f>" in text  # first and latest match as full dates
    assert "**RR per match** (newest first)\n🏁 ` RR  Map" in text
    rows = text.split("**RR per match**")[1].splitlines()[2:5]
    assert [r[:6] for r in rows] == ["✅ `+20", "❌ `-10", "✅ `+15"]
    assert "refunded" not in text and "Updated <t:" in text
    assert "refunded" in mmr_text(mmr_report([20, -10], refund=True))


def test_mmr_card_with_no_matches():
    report = mmr_report([])
    report.summary = None
    assert "No ranked matches" in mmr_text(report)


async def test_leaderboard_rows_are_short_and_the_footer_says_when():
    rows = [{"name": "bob", "tag": "na1", "rank": "Gold 3", "elo": 40,
             "last_updated": "2026-01-10 12:00:00"}]  # fmt: skip
    post = layout_text(views.board_post(rows, 0))  # the nightly post
    assert "❔ `1  Gold 3  40` bob#na1" in post
    assert "1 player • Ranks updated <t:" in post and "Page" not in post
    screen = views.leaderboard_post(rows, None, views.BoardState(), 1)
    text = layout_text(screen)
    assert "❔ `1  Gold 3  40` bob#na1" in text
    assert "1 player • Ranks updated <t:" in text and "Page" not in text
    [menu] = [c.item for c in screen.walk_children() if hasattr(c, "item")]
    assert menu.placeholder == "Pick a board"  # the boards are in one menu
    assert menu.options[0].value == "ranks.a.0" and menu.options[0].default

    async def stats(interaction):
        pass

    pied = PiBoard([{**rows[0], "count": 3, "place": 1}], 10, 12, "e9a3", [], 4)
    card = views.PlacementCard({**rows[0], "place": 1}, 1, pied, stats)
    card.redraw()
    text = layout_text(card)
    assert text.startswith("## 🏆 bob#na1\n-# Leaderboard\n**#1** of 1 player\n")
    assert "π Games pied • **0** this act • **3** (#1) all time" in text
    assert "Rank updated <t:" in text
    [button] = [c for c in card.walk_children() if isinstance(c, discord.ui.Button)]
    assert button.label == "Stats" and button.anyone  # anyone can open them
    [top] = [c for c in card.walk_children() if isinstance(c, discord.ui.Section)]
    assert top.accessory.description == "Gold 3 emblem"


async def test_all_stored_matches_says_how_far_back_they_go():
    report = await stats_report()
    assert "oldest HenrikDev has" not in views.stats_overview(report).headline
    report.period = "all"
    oldest = rules.parse_time(report.matches[-1]["meta"]["started_at"])
    page = views.stats_overview(report)
    assert page.name == "Overview • All stored matches"
    assert (
        f"Competitive matches** • from {embeds.date(oldest)}, the oldest HenrikDev "
        "has" in page.headline
    )


async def test_games_pied_says_when_the_last_one_was():
    from datetime import UTC, datetime

    report = await stats_report()
    report.totals.log_games, report.totals.log = 2, {"pi": 1}
    game = report.matches[1]
    game["stats"] = {**game["stats"], "log": {"pi": 1}}
    moment = rules.parse_time(game["meta"]["started_at"])
    pied = page_parts(views.stats_overview(report))["π Games pied"]
    assert pied == f"• **1** • 50.0% chance to pi • {embeds.relative(moment)}"
    row = {"name": "me", "tag": "NA1", "count": 2, "place": 1,
           "last_pi": "2026-12-20T00:00:00Z"}  # fmt: skip
    then = embeds.relative(datetime(2026, 12, 20, tzinfo=UTC))
    header, line = views.pi_lines([row], 0).splitlines()
    assert "Player" in header and "Pied" in header
    assert line.endswith("` me#NA1") and " 2      -`" in line  # no time: it wraps
    assert then not in line


async def test_a_game_that_ended_on_pi_counts_as_exact():
    report = await stats_report()
    report.totals.log_games, report.totals.log = 4, {"pi": 2, "pi_end": 1}
    pied = page_parts(views.stats_overview(report))["π Games pied"]
    assert pied.startswith("• **2** • 50.0% chance to pi • 🎯 **1** ended 3/14")
    row = {"name": "me", "tag": "NA1", "count": 2, "exact": 1, "place": 1}
    assert " 2      1`" in views.pi_lines([row], 0).splitlines()[1]

    async def stats(interaction):
        pass

    entry = {"name": "me", "tag": "NA1", "rank": "Gold 3", "elo": 40, "place": 1}
    pied_board = PiBoard([row], 4, 4, "e9a3", [], 0)
    card = views.PlacementCard(entry, 1, pied_board, stats)
    card.redraw()
    text = layout_text(card)
    assert "🎯 Ended 3/14 • **0** this act • **1** all time" in text
    no_exact = PiBoard([{**row, "exact": 0}], 4, 4, "e9a3", [], 0)
    card = views.PlacementCard(entry, 1, no_exact, stats)
    card.redraw()
    assert "Ended 3/14" not in layout_text(card)  # only once someone has one


def test_ending_a_game_on_3_14_is_an_exact_pi():
    from butterbot.features.valorant import rounds

    assert rounds.ended_on({"kills": 3, "deaths": 14}, rounds.PI_SCORE)
    assert not rounds.ended_on({"kills": 4, "deaths": 15}, rounds.PI_SCORE)


async def test_4_20s_and_goose_eggs_show_only_when_the_player_has_one():
    report = await stats_report()
    report.totals.log_games, report.totals.log = 4, {"pi": 1}
    parts = page_parts(views.stats_overview(report))
    assert "🌿 4/20s" not in parts and "🥚 Goose eggs" not in parts
    report.totals.log = {"pi": 1, "blaze": 2, "blaze_end": 1, "zero": 1}
    parts = page_parts(views.stats_overview(report))
    assert parts["🌿 4/20s"] == "• **2** • 🎯 **1** ended 4/20"
    assert parts["🥚 Goose eggs"] == "• **1**"

    async def stats(interaction):
        pass

    entry = {"name": "me", "tag": "NA1", "rank": "Gold 3", "elo": 40, "place": 1}
    row = {"name": "me", "tag": "NA1", "count": 1, "exact": 0, "place": 3}
    board = PiBoard([], 4, 4, "e9a3", [], 0, others={"zero": ([row], [])})
    card = views.PlacementCard(entry, 1, board, stats)
    card.redraw()
    text = layout_text(card)
    assert "🥚 Goose eggs • **0** this act • **1** (#3) all time" in text
    assert "4/20s" not in text  # none of those


def test_a_lookup_shows_openers_and_placings_as_shares():
    async def stats(interaction):
        pass

    entry = {"name": "me", "tag": "NA1", "rank": "Gold 3", "elo": 40, "place": 1}
    fb = {"name": "me", "tag": "NA1", "count": 41, "rounds": 290, "rate": 41 / 290,
          "exact": 0, "place": 2}  # fmt: skip
    mvp = {"name": "me", "tag": "NA1", "count": 25, "games": 100, "rate": 0.25,
           "exact": 0, "place": 1}  # fmt: skip
    board = PiBoard([], 4, 4, "e9a3", [], 0,
                    others={"fb": ([fb], [fb]), "mvp": ([mvp], [])})  # fmt: skip
    card = views.PlacementCard(entry, 1, board, stats)
    card.redraw()
    text = layout_text(card)
    assert "🩸 First bloods • **14.1%** (#2) this act • **14.1%** (#2) all time" in text
    assert "First deaths" not in text  # not on that board (too few games)
    assert "⭐ Match MVP • **25.0%** (#1) all time" in text
    low = {**mvp, "shots": 100, "games": 0}
    board.others["hs_low"] = ([low], [])
    card.redraw()
    assert "Lowest headshot" not in layout_text(card)  # its highest twin says it
