"""TFT: the Riot client (over a fake HTTP session) and the /tft cog's command,
autocomplete and name job."""

import pytest

from butterbot.features.tft import api as api_module
from butterbot.features.tft.api import (
    ApiUnavailable,
    PlayerNotFound,
    RateLimited,
    RiotClient,
    TftNotConfigured,
)
from butterbot.features.tft.cog import Tft, error_text, error_title
from butterbot.features.tft.service import NoGames, TftService
from butterbot.features.tft.views import TftStatsScreen
from tests.fakes import FakeBot, FakeInteraction, layout_text, press
from tests.fakes import refused as refusal
from tests.tft.test_tft import GAMES, GOLD, NAMES, FakeApi


class Response:
    def __init__(self, status, body=None, headers=None):
        self.status, self.body, self.headers = status, body, headers or {}

    async def json(self):
        return self.body

    async def read(self):
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class Session:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.urls: list[str] = []
        self.headers: list[dict] = []

    def get(self, url, headers=None, timeout=None):
        self.urls.append(url)
        self.headers.append(headers or {})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def client(*answers, key="secret"):
    session = Session(*answers)
    return RiotClient(api_key=key, session=session), session


# ---------------- The client ----------------


async def test_requests_go_to_the_regions_hosts_and_are_cached():
    riot, session = client(
        Response(200, {"puuid": "p", "gameName": "Butter", "tagLine": "pop"}),
        Response(200, ["m1"]),
        Response(200, [{"queueType": "RANKED_TFT"}]),
    )
    assert (await riot.account("butter pop", "NA1", "oce"))["puuid"] == "p"
    await riot.account("butter pop", "NA1", "oce")  # cached: no request
    assert await riot.match_ids("p", "euw", 30) == ["m1"]
    await riot.league("p", "kr")
    assert session.urls == [
        # accounts always go to americas: the sea cluster doesn't serve them
        "https://americas.api.riotgames.com/riot/account/v1/accounts/by-riot-id/"
        "butter%20pop/NA1",
        "https://europe.api.riotgames.com/tft/match/v1/matches/by-puuid/p/ids?count=30",
        "https://kr.api.riotgames.com/tft/league/v1/by-puuid/p",
    ]
    assert session.headers[0] == {"X-Riot-Token": "secret"}


@pytest.mark.parametrize(
    "answer, error",
    [
        (Response(404), PlayerNotFound),
        (Response(400), PlayerNotFound),  # a Riot ID it can't read
        (Response(429, headers={"Retry-After": "7"}), RateLimited),
        (Response(403), ApiUnavailable),  # a wrong or expired key
        (TimeoutError(), ApiUnavailable),
    ],
)
async def test_riot_errors(answer, error):
    riot, _ = client(answer)
    with pytest.raises(error) as raised:
        await riot.match("NA1_1", "na")
    if error is RateLimited:
        assert raised.value.retry_after == 7
        assert riot.limiter._delay(0) > 6  # everything waits out Retry-After


async def test_matches_are_not_cached_and_names_are_escaped():
    riot, session = client(
        Response(200, {"info": {}}), Response(200, {"info": {}}), Response(200, {})
    )
    await riot.match("NA1_1", "na")
    await riot.match("NA1_1", "na")  # asked again: saved games replace a cache
    await riot.account("a/b", "x y", "na")
    assert len(session.urls) == 3
    assert session.urls[2].endswith("/by-riot-id/a%2Fb/x%20y")


async def test_no_key_says_so_before_asking():
    riot, session = client(key="")
    with pytest.raises(TftNotConfigured):
        await riot.account("a", "b", "na")
    assert session.urls == []


async def test_static_data_needs_no_key():
    riot, session = client(Response(200, b"{}"), Response(500), key="")
    assert await riot.static_data() == b"{}"
    assert session.urls == [api_module.CDRAGON]
    with pytest.raises(ApiUnavailable):
        await riot.static_data()


# ---------------- The cog ----------------


@pytest.fixture
async def cog(db):
    cog = Tft(FakeBot(db))
    await cog.repo.replace_names(NAMES)
    cog.service = TftService(FakeApi(GAMES, GOLD), cog.repo)
    return cog


async def test_stats_posts_the_overview_with_tabs(cog):
    i = FakeInteraction()
    await cog.stats.callback(cog, i, " Me ", "#NA1", None, None)
    [reply] = i.followups
    assert isinstance(reply["view"], TftStatsScreen)
    assert layout_text(reply["view"]).startswith("## 🧩 Me#NA1")
    assert (
        reply["view"].report.queue == "ranked" and reply["view"].report.region == "na"
    )


async def test_stats_without_a_name_or_a_link_says_how_to_name_one(cog):
    i = FakeInteraction()
    await cog.stats.callback(cog, i, None, None, None, None)
    [reply] = i.sent
    text = layout_text(reply["view"])
    assert reply["ephemeral"] and i.modals == []  # a card, not a form
    assert "`/tft stats name:Sam tag:NA1`" in text and "`/link" in text


async def test_refresh_looks_up_again_once_per_cooldown(cog):
    i = FakeInteraction()
    await cog.stats.callback(cog, i, "Me", "NA1", None, None)
    screen = i.followups[0]["view"]
    first = FakeInteraction()
    await press(screen, "Refresh", first)
    assert first.original_edits and not first.sent  # redrawn, nothing refused
    again = FakeInteraction()
    await press(screen, "Refresh", again)
    [refused] = again.sent
    assert refused["ephemeral"] and "looked up moments ago" in (
        refused["embed"].description
    )


async def test_a_failed_refresh_can_be_tried_again(cog):
    i = FakeInteraction()
    await cog.stats.callback(cog, i, "Me", "NA1", None, None)
    screen = i.followups[0]["view"]
    cog.service.api.account = _fail
    hit = FakeInteraction()
    await press(screen, "Refresh", hit)
    assert "Riot's API" in hit.followups[-1]["embed"].description
    assert not cog.service.refreshes.left(screen.key)


async def _fail(*args):
    raise ApiUnavailable()


async def test_stats_errors_are_private(cog):
    i = FakeInteraction()
    await cog.stats.callback(cog, i, "nobody", "NA1", None, None)
    [reply] = i.sent or i.followups
    assert reply["ephemeral"] and reply["embed"].title.endswith("Player not found")


@pytest.mark.parametrize(
    "error, text, title",
    [
        (TftNotConfigured(), "isn't set up", "TFT unavailable"),
        (PlayerNotFound(), "**a#b** wasn't found", "Player not found"),
        (RateLimited(12), "12 seconds", "Slow down"),
        (ApiUnavailable(), "isn't responding", "TFT unavailable"),
        (NoGames("None here."), "None here.", "No games"),
    ],
)
def test_error_messages(error, text, title):
    assert text in error_text(error, "a", "b")
    assert error_title(error) == title


async def test_autocomplete_offers_saved_players(cog):
    await cog.service.stats("me", "na1", "na", "ranked")
    i = FakeInteraction()
    assert [c.value for c in await cog.name_autocomplete(i, "m")] == ["Me"]
    i.namespace = type("N", (), {"name": "me"})()
    assert [c.value for c in await cog.tag_autocomplete(i, "")] == ["NA1"]
    assert [c.value for c in await cog.name_autocomplete(i, "@m")] == ["Me"]
    i.namespace.name = "@me"
    assert [c.value for c in await cog.tag_autocomplete(i, "#n")] == ["NA1"]


async def test_the_name_job_keeps_the_names(cog, monkeypatch):
    async def static_data():
        return b'{"items": [{"apiName": "X", "name": "Ex"}]}'

    cog.service.api.static_data = static_data
    await cog.refresh_names.coro(cog)
    assert await cog.repo.names() == {"X": "Ex"}
    assert cog.refresh_names.coro.__doc__.startswith("Downloads unit")


async def test_leaderboard_command_shows_saved_ranks(cog):
    await cog.stats.callback(cog, FakeInteraction(), "Me", "NA1", None, None)
    i = FakeInteraction()
    await cog.leaderboard.callback(cog, i, None, None)
    [reply] = i.followups
    text = layout_text(reply["view"])
    assert "## 🧩 TFT Leaderboard" in text
    assert "❔ `1  Gold II  45` Me#NA1" in text


async def test_leaderboard_finds_one_players_place(cog):
    await cog.stats.callback(cog, FakeInteraction(), "Me", "NA1", None, None)
    await cog.leaderboard.callback(cog, i := FakeInteraction(), "@me", "#na1")
    text = layout_text(i.followups[0]["view"])
    assert "**#1** of 1 player\n**Gold II** • 45 LP" in text
    i = FakeInteraction()
    reply = await refusal(cog, i, cog.leaderboard.callback(cog, i, "nobody", "x"))
    assert "isn't on the ranked leaderboard" in reply["embed"].description
    i = FakeInteraction()
    await refusal(cog, i, cog.leaderboard.callback(cog, i, "me", None))


async def test_the_daily_post_names_its_event(cog, monkeypatch):
    sent = []

    async def broadcast(bot, column, post, view=None, event=None):
        sent.append((column, layout_text(post).split("\n")[0], event))

    monkeypatch.setattr(cog.bot.channels, "broadcast", broadcast)
    await cog.daily_leaderboard.coro(cog)
    assert sent == []  # nobody ranked: no post
    await cog.stats.callback(cog, FakeInteraction(), "Me", "NA1", None, None)
    await cog.daily_leaderboard.coro(cog)
    assert sent == [
        ("leaderboard_announcements_channel_id", "## 🧩 TFT Leaderboard", "tft")
    ]


async def test_the_rank_job_waits_for_a_key(cog):
    cog.api.api_key = ""
    await cog.refresh_ranks.coro(cog)  # no key: does nothing
    cog.api.api_key = "key"
    await cog.stats.callback(cog, FakeInteraction(), "Me", "NA1", None, None)
    await cog.refresh_ranks.coro(cog)


async def test_the_daily_posts_pages_are_drawn_from_the_board_now(cog):
    await cog.cog_load()  # registers the post's lasting buttons
    assert cog.bot.dynamic_items
    await cog.stats.callback(cog, FakeInteraction(), "Me", "NA1", None, None)
    post = await cog._board_page(None, "", 3)  # past the end: the last page
    assert layout_text(post).startswith("## 🧩 TFT Leaderboard")
    assert "Page 1/1" not in layout_text(post)  # one page: no page count
    assert post.timeout is None


async def test_tft_remove_takes_players_off_the_board(cog):
    from tests.fakes import pick_many

    await cog.stats.callback(cog, FakeInteraction(), "Me", "NA1", None, None)
    await cog.remove.callback(cog, i := FakeInteraction())
    panel = i.sent[0]["view"]
    assert "Me#NA1" in [
        o.label for o in panel.children[0].children[2].children[0].options
    ]
    await pick_many(panel, ["me#na1"], FakeInteraction())
    await press(panel, "Remove 1 player", FakeInteraction())
    assert "✅ Removed **1 player**: Me#NA1" in layout_text(panel)
    assert await cog.service.leaderboard() == []


# ---------------- Linked accounts (/link) ----------------


async def test_stats_without_a_name_shows_your_linked_account(cog):
    from butterbot.features.riot.rules import Link

    await cog.bot.riot_links.save(Link(1, "Me", "NA1", tft_puuid="me", tft_region="na"))
    i = FakeInteraction()
    await cog.stats.callback(cog, i, None, None, None, None)
    [reply] = i.followups
    assert layout_text(reply["view"]).startswith("## 🧩 Me#NA1")


async def test_linking_finds_the_tft_account_and_saves_it_to_the_board(cog):
    found = await cog._find("me", "na1", "eu")  # a Valorant region: TFT finds its own
    assert (found.name, found.tag, found.puuid, found.region) == (
        "Me",
        "NA1",
        "me",
        "na",
    )
    assert [p["name"] for p in await cog.repo.players()] == ["Me"]
    assert await cog._find("nobody", "x", None) is None


async def test_a_linked_tft_player_who_renamed_is_followed(cog):
    from butterbot.features.riot.rules import Link

    await cog.bot.riot_links.save(
        Link(1, "Old", "NA1", tft_puuid="me", tft_region="na")
    )
    looked_up = []

    async def lookup(name, tag):
        looked_up.append(name)
        if name == "Old":
            raise PlayerNotFound("account")
        return "report"

    async def renamed(puuid):
        return ("Me", "NA1")

    cog.service.renamed = renamed
    link = await cog.bot.riot_links.get(1)
    assert await cog._follow(link, lookup, "Old", "NA1") == "report"
    assert looked_up == ["Old", "Me"]
