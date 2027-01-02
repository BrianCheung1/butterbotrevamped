"""The Activity's daily blackjack run (decision 0020): the same deal for
everyone, moves checked and saved, replays, boards and the web routes."""

from datetime import datetime

import pytest
from aiohttp.test_utils import TestClient, TestServer

from butterbot.features.activity.service import ActivityService
from butterbot.features.activity.web import build_app
from butterbot.features.dailygames import rules
from butterbot.features.dailygames.blackjack_run import BlackjackRun, Refused
from butterbot.features.dailygames.views import Finished, ResultCard, result_text
from tests.activity.test_activity import CODE, TOKEN, discord_api  # noqa: F401
from tests.fakes import FakeBot

KEY = rules.deal_key("secret")
DAY = "2027-01-02"


def finish(run: BlackjackRun, bet: str = "b:100") -> BlackjackRun:
    """Bet and stand on every hand left."""
    while run.phase != "done":
        run.apply(bet if run.phase == "bet" else "s")
    return run


# ---------------- The deal ----------------


def test_everyone_gets_the_same_deal_and_each_day_a_new_one():
    one, two = BlackjackRun(KEY, DAY), BlackjackRun(KEY, DAY)
    one.apply("b:100")
    two.apply("b:500")
    assert one.game.hands == two.game.hands and one.game.dealer == two.game.dealer
    other_day = BlackjackRun(KEY, "2027-01-03")
    other_day.apply("b:100")
    other_key = BlackjackRun(rules.deal_key("another"), DAY)
    other_key.apply("b:100")
    piles = rules.piles(KEY, DAY, 0)
    assert piles != rules.piles(KEY, "2027-01-03", 0)
    assert piles != rules.piles(rules.deal_key("another"), DAY, 0)


def test_each_hand_starts_the_same_whatever_came_before():
    """Hitting in hand 1 doesn't move hand 2's cards, and the dealer's cards
    never depend on the player's moves (their own pile)."""
    for day in ("2027-01-02", "2027-01-05", "2027-02-11"):
        stood, hit = BlackjackRun(KEY, day), BlackjackRun(KEY, day)
        stood.apply("b:100")
        hit.apply("b:100")
        if stood.phase == "play":
            stood.apply("s")
            while hit.phase == "play":
                hit.apply("h" if hit.can()["hit"] else "s")
        stood.apply("b:100")
        hit.apply("b:100")
        second = (stood.game or stood.last), (hit.game or hit.last)
        assert second[0].hands[0][:2] == second[1].hands[0][:2]
        assert second[0].dealer[:2] == second[1].dealer[:2]


def test_the_dealer_draws_the_same_whatever_the_player_does():
    key = rules.deal_key("dealer test")
    for day in (f"2027-03-{d:02}" for d in range(1, 29)):
        stood, hit = BlackjackRun(key, day), BlackjackRun(key, day)
        stood.apply("b:100")
        if stood.phase != "play":
            continue  # a blackjack ended it at the deal
        stood.apply("s")
        hit.apply("b:100")
        hit.apply("h")
        if hit.phase == "play":
            hit.apply("s")
        if rules.cards.hand_value(hit.last.hands[0]) <= 21:
            # Both played on: the dealer finished from the same pile.
            assert stood.last.dealer == hit.last.dealer
            return
    pytest.fail("no day where both hands stayed under 21")


def test_a_replay_gives_the_same_run():
    run = BlackjackRun(KEY, DAY)
    while run.phase != "done":
        if run.phase == "bet":
            run.apply("b:150")
        else:
            hit = run.can()["hit"] and len(run.game.hand) < 3
            run.apply("h" if hit else "s")
    again = BlackjackRun(KEY, DAY, run.actions)
    assert (again.chips, again.played, again.phase) == (run.chips, run.played, "done")
    assert run.played == rules.HANDS


# ---------------- Moves ----------------


def test_bets_and_moves_are_checked():
    run = BlackjackRun(KEY, DAY)
    for bad in ("b:5", "b:1001", "b:abc", "b:-10", "b:१००", "h", "x", None):
        with pytest.raises(Refused):
            run.apply(bad)
    assert run.actions == [] and run.chips == rules.START_CHIPS
    run.apply("b:" + "0" * 500 + "100")
    assert run.actions == ["b:100"]  # saved without the zeros
    run = BlackjackRun(KEY, DAY)
    run.apply("b:1000")  # all in
    if run.phase == "play":
        with pytest.raises(Refused):
            run.apply("d")  # no chips left to double with
        assert run.can()["double"] is False
        with pytest.raises(Refused):
            run.apply("b:100")  # finish this hand first


def test_the_dealers_second_card_stays_hidden_in_play():
    for day in (f"2027-04-{d:02}" for d in range(1, 29)):
        run = BlackjackRun(KEY, day)
        run.apply("b:100")
        if run.phase == "play":
            shown = run.shown()
            assert shown["table"]["dealer"] == [run.game.dealer[0], "?"]
            assert shown["table"]["dealer_value"] is None
            run.apply("s")
            assert run.shown()["table"]["dealer"] == run.last.dealer
            return
    pytest.fail("every hand ended at the deal")


def test_a_run_ends_early_when_the_chips_run_out():
    for day in (f"2027-05-{d:02}" for d in range(1, 29)):
        run = BlackjackRun(KEY, day)
        run.apply("b:1000")
        while run.phase == "play":
            run.apply("s")
        if run.chips == 0:
            assert run.phase == "done" and run.played == 1
            with pytest.raises(Refused):
                run.apply("b:10")
            return
    pytest.fail("never lost an all-in")


def test_the_streak_of_days_played():
    assert rules.streak([], DAY) == 0
    assert rules.streak(["2027-01-02", "2027-01-01", "2026-12-31"], DAY) == 3
    assert rules.streak(["2027-01-01", "2026-12-31"], DAY) == 2  # today not played yet
    assert rules.streak(["2026-12-31"], DAY) == 0
    assert rules.streak(["2027-01-02", "2026-12-31"], DAY) == 1
    assert rules.week_start("2027-01-03") == "2026-12-28"  # a Sunday: from Monday


# ---------------- The service ----------------


@pytest.fixture
def games(db):
    bot = FakeBot(db)
    service = bot.daily_games
    service.use_secret("secret")
    service.clock = [datetime(2027, 1, 2, 12, 0)]
    service.now = lambda: service.clock[0]
    return service


async def test_moves_are_saved_and_a_finished_run_is_closed(games):
    played = await games.play(1, "Sam", "b:100")
    assert played.run.actions == ["b:100"]
    again = await games.blackjack(1)
    assert again.actions == ["b:100"]  # read back from the table
    with pytest.raises(Refused):
        await games.play(1, "Sam", "b:100")  # a hand is in play, or finish first
    while not played.finished:
        run = await games.blackjack(1)
        played = await games.play(1, "Sam", "b:100" if run.phase == "bet" else "s")
    with pytest.raises(Refused, match="today's run"):
        await games.play(1, "Sam", "b:100")
    games.clock[0] = datetime(2027, 1, 3, 9, 0)  # the next day: a new run
    assert (await games.blackjack(1)).actions == []


async def test_a_run_open_at_midnight_counts_for_its_day(games):
    games.clock[0] = datetime(2027, 1, 2, 23, 59)
    await games.play(1, "Sam", "b:100")
    games.clock[0] = datetime(2027, 1, 3, 0, 5)  # in the grace minutes
    run = await games.blackjack(1)
    assert run.day == "2027-01-02" and run.actions == ["b:100"]
    games.clock[0] = datetime(2027, 1, 3, 0, 6)
    while run.phase != "done":
        run = (await games.play(1, "Sam", "b:100" if run.phase == "bet" else "s")).run
    assert run.day == "2027-01-02"
    assert await games.place_on(run.day, 1, None) == 1  # on its own day's board
    assert await games.place_on("2027-01-03", 1, None) is None
    games.clock[0] = datetime(2027, 1, 3, 0, 30)  # past them: today's run
    assert (await games.blackjack(1)).day == "2027-01-03"


async def test_boards_rank_today_and_the_week(games):
    key = games.key
    for user, day, bet in ((1, "2027-01-01", "b:100"), (1, DAY, "b:100"),
                           (2, DAY, "b:100"), (3, DAY, "b:200")):  # fmt: skip
        run = finish(BlackjackRun(key, day), bet)
        await games.repo.save(
            rules.BLACKJACK, day, user, f"P{user}", run.actions, run.chips
        )
    await games.play(4, "Unfinished", "b:100")  # not on the boards
    today = await games.board("today", None, 2)
    assert {r["user_id"] for r in today} == {1, 2, 3}
    scores = [r["score"] for r in today]
    assert scores == sorted(scores, reverse=True)
    # 1 and 2 played the same moves on the same deal: a tie shares a place
    one, two = (next(r for r in today if r["user_id"] == u) for u in (1, 2))
    assert one["score"] == two["score"] and one["place"] == two["place"]
    assert two["you"] and not one["you"]
    week = await games.board("week", None, 1)
    assert next(r for r in week if r["user_id"] == 1)["days"] == 2
    server = await games.board("today", {2, 3}, 2)
    assert {r["user_id"] for r in server} == {2, 3}
    assert await games.streak(1) == 2


# ---------------- The result card ----------------


def test_the_result_card():
    text = result_text(Finished(5, 2350, 1, 3))
    assert "<@5>" in text and "2,350 chips" in text and "+1,350" in text
    assert "#1 today" in text and "3 days in a row" in text
    assert "days in a row" not in result_text(Finished(5, 900, None, 1))
    late = result_text(Finished(5, 900, 2, 1, late=True))
    assert "yesterday's blackjack run" in late and "#2 yesterday" in late
    card = ResultCard(lambda i: None, Finished(5, 900, 2, 1))
    assert any(
        getattr(c, "custom_id", None) == "dailygames:play" for c in card.walk_children()
    )
    blank = ResultCard(lambda i: None).walk_children()
    assert [c.custom_id for c in blank if hasattr(c, "custom_id")] == [
        "dailygames:play"
    ]


# ---------------- The routes ----------------


async def test_the_daily_routes(db, discord_api):  # noqa: F811
    bot = FakeBot(db)
    bot.daily_games.use_secret("secret")
    service = ActivityService(bot.economy, lambda: 777, "secret")
    told = []

    async def announce(*args):
        told.append(args)

    app = build_app(
        service, bot.daily_games, lambda g, u: {123} if g == 9 else None, announce
    )
    auth = {"Authorization": f"Bearer {TOKEN}"}
    async with TestClient(TestServer(app)) as client:
        for prefix in ("", "/.proxy"):
            assert (await client.get(f"{prefix}/api/daily")).status == 401
        state = await (await client.get("/api/daily?guild=9", headers=auth)).json()
        assert state["run"]["phase"] == "bet" and state["server"] is True
        assert state["boards"] == {"today": [], "week": []}
        bad = await client.post("/api/blackjack", headers=auth, json={"action": "b:1"})
        assert bad.status == 400 and "Bet from" in (await bad.json())["error"]
        junk = await client.post("/api/blackjack", headers=auth, data="not json")
        assert junk.status == 400
        run = state["run"]
        while run["phase"] != "done":
            action = "b:100" if run["phase"] == "bet" else "s"
            answer = await client.post(
                "/.proxy/api/blackjack",
                headers=auth,
                json={"action": action, "guild": "9", "channel": "44"},
            )
            assert answer.status == 200
            state = await answer.json()
            run = state["run"]
            if run["phase"] == "play":
                assert run["table"]["dealer"][1] == "?"
        [(user, finished, guild, channel)] = told  # posted once, when it ended
        assert (user, finished.chips, guild, channel) == (123, run["chips"], 9, 44)
        assert state["boards"]["today"][0]["score"] == run["chips"]
        assert state["streak"] == 1
    await service.close()


async def test_games_opens_the_activity(db, monkeypatch):
    from butterbot.features.activity.cog import Activity
    from tests.fakes import FakeInteraction

    monkeypatch.setenv("DISCORD_CLIENT_SECRET", "secret")
    cog = Activity(FakeBot(db))
    interaction = FakeInteraction()
    opened = []

    async def launch():
        opened.append(True)

    interaction.response.launch_activity = launch
    await cog.games.callback(cog, interaction)
    assert opened == [True]

    monkeypatch.delenv("DISCORD_CLIENT_SECRET")
    off = Activity(FakeBot(db))
    interaction = FakeInteraction()
    await off.games.callback(off, interaction)
    assert "switched on" in interaction.sent[-1]["embed"].description


async def test_games_is_quiet_when_discord_refuses_the_launch(db, monkeypatch):
    """Discord refuses a launch on a platform the Activity isn't on for (50231)
    and then drops the interaction: the refusal can't arrive, and that's no crash."""
    import discord

    from butterbot.features.activity.cog import Activity
    from tests.fakes import FakeInteraction

    monkeypatch.setenv("DISCORD_CLIENT_SECRET", "secret")
    cog = Activity(FakeBot(db))
    interaction = FakeInteraction()
    gone = discord.NotFound(type("R", (), {"status": 404, "reason": "x"})(), "gone")

    async def refused():
        raise discord.HTTPException(
            type("R", (), {"status": 400, "reason": "x"})(), "platform"
        )

    async def dead(*args, **kwargs):
        raise gone

    interaction.response.launch_activity = refused
    interaction.response.send_message = dead
    await cog.games.callback(cog, interaction)  # no exception
