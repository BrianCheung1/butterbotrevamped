"""The Activity's back end (decision 0019): the rules, the token exchange and
the who-is-this lookup against a stand-in Discord, and the web routes."""

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from butterbot.features.activity import rules
from butterbot.features.activity.service import ActivityService, SignInFailed
from butterbot.features.activity.web import build_app
from tests.fakes import FakeBot

CODE = "abcDEF1234567890"
TOKEN = "tok.abc-1234567890"


def test_rules():
    assert rules.port(None) == rules.port("") == rules.port("80") == rules.DEFAULT_PORT
    assert rules.port(" 9000 ") == 9000
    assert rules.valid_code(CODE) and not rules.valid_code("short")
    assert not rules.valid_code(None) and not rules.valid_code("a b c d e f g h i j")
    assert rules.bearer(f"Bearer {TOKEN}") == TOKEN
    assert rules.bearer(TOKEN) is None and rules.bearer("Bearer bad token!") is None
    assert rules.bearer(None) is None


@pytest.fixture
async def discord_api(monkeypatch):
    """A stand-in for Discord's OAuth2 token and /users/@me endpoints."""
    calls = []

    async def token(request):
        form = await request.post()
        calls.append(("token", dict(form)))
        if form.get("code") != CODE or form.get("client_secret") != "secret":
            return web.json_response({"error": "invalid_grant"}, status=400)
        return web.json_response({"access_token": TOKEN, "token_type": "Bearer"})

    async def me(request):
        calls.append(("me", request.headers.get("Authorization")))
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return web.json_response({"message": "401: Unauthorized"}, status=401)
        return web.json_response({"id": "123", "username": "sam", "global_name": "Sam"})

    app = web.Application()
    app.router.add_post("/oauth2/token", token)
    app.router.add_get("/users/@me", me)
    server = TestServer(app)
    await server.start_server()
    monkeypatch.setattr(rules, "TOKEN_URL", str(server.make_url("/oauth2/token")))
    monkeypatch.setattr(rules, "ME_URL", str(server.make_url("/users/@me")))
    yield calls
    await server.close()


@pytest.fixture
async def service(db, discord_api):
    bot = FakeBot(db)
    await bot.economy.repo.set_wallet(123, 4_500)
    clock = [0.0]
    found = ActivityService(bot.economy, lambda: 777, "secret", clock=lambda: clock[0])
    found.clock_now = clock
    yield found
    await found.close()


async def test_a_code_is_traded_for_a_token_with_the_secret(service, discord_api):
    assert await service.exchange(CODE) == TOKEN
    [(_, form)] = discord_api
    assert form["client_id"] == "777" and form["grant_type"] == "authorization_code"
    with pytest.raises(SignInFailed):
        await service.exchange("wrongcode12345")  # Discord says no
    with pytest.raises(SignInFailed):
        await service.exchange("x")  # never sent: not a code
    assert len(discord_api) == 2


async def test_who_a_token_belongs_to_is_remembered_a_while(service, discord_api):
    me = await service.me(TOKEN)
    assert (me.user_id, me.name, me.wallet) == (123, "Sam", 4_500)
    assert me.as_json()["id"] == "123"  # a string: JavaScript can't hold the number
    await service.me(TOKEN)
    assert len(discord_api) == 1  # remembered
    service.clock_now[0] += rules.WHO_FOR
    await service.me(TOKEN)
    assert len(discord_api) == 2  # asked again after WHO_FOR
    with pytest.raises(SignInFailed):
        await service.me("not.a-valid-token")


async def test_the_routes(service):
    async with TestClient(TestServer(build_app(service))) as client:
        for prefix in ("", "/.proxy"):  # Discord's proxy adds /.proxy
            page = await client.get(f"{prefix}/")
            assert page.status == 200 and "Butterbot" in await page.text()
            script = await client.get(f"{prefix}/static/app.js")
            assert script.status == 200 and "DiscordSDK" in await script.text()
            config = await client.get(f"{prefix}/api/config")
            assert (await config.json()) == {"client_id": "777"}

            bad = await client.post(f"{prefix}/api/token", json={"code": "nope"})
            assert bad.status == 401
            good = await client.post(f"{prefix}/api/token", json={"code": CODE})
            assert (await good.json()) == {"access_token": TOKEN}
            assert good.headers["Cache-Control"] == "no-store"

            anon = await client.get(f"{prefix}/api/me")
            assert anon.status == 401
            me = await client.get(
                f"{prefix}/api/me", headers={"Authorization": f"Bearer {TOKEN}"}
            )
            assert (await me.json())["wallet"] == 4_500

        junk = await client.post("/api/token", data="not json")
        assert junk.status == 401
        huge = await client.post("/api/token", data="x" * (rules.MAX_BODY + 1))
        assert huge.status == 413
        assert (await client.get("/static/../cog.py")).status in (403, 404)


async def test_config_waits_for_login(db):
    service = ActivityService(FakeBot(db).economy, lambda: None, "secret")
    async with TestClient(TestServer(build_app(service))) as client:
        assert (await client.get("/api/config")).status == 503
        assert (await client.post("/api/token", json={"code": CODE})).status == 401
    await service.close()


async def test_the_activity_is_off_without_a_secret(db, monkeypatch):
    from butterbot.features.activity.cog import Activity

    monkeypatch.delenv("DISCORD_CLIENT_SECRET", raising=False)
    cog = Activity(FakeBot(db))
    assert cog.service is None
    await cog.cog_load()
    assert cog.runner is None
    await cog.cog_unload()

    monkeypatch.setenv("DISCORD_CLIENT_SECRET", "secret")
    cog = Activity(FakeBot(db))
    await cog.cog_load()  # not logged in (tests): no server
    assert cog.service is not None and cog.runner is None
    await cog.cog_unload()


async def test_calls_to_discord_are_capped(service, discord_api, monkeypatch):
    """Anyone can reach the page: past CALLS_PER_MINUTE it answers 429 without
    calling Discord, so bad requests can't get the bot's address blocked."""
    from butterbot.features.activity.service import Busy

    monkeypatch.setattr(rules, "CALLS_PER_MINUTE", 2)
    with pytest.raises(SignInFailed):
        await service.exchange("wrongcode12345")
    await service.exchange(CODE)
    with pytest.raises(Busy):
        await service.exchange(CODE)
    assert len(discord_api) == 2  # the third never went out
    async with TestClient(TestServer(build_app(service))) as client:
        busy = await client.post("/api/token", json={"code": CODE})
        assert busy.status == 429 and (await busy.json()) == {"error": "busy"}
        who = await client.get("/api/me", headers={"Authorization": f"Bearer {TOKEN}"})
        assert who.status == 429
    service.clock_now[0] += 60  # a minute later
    assert await service.exchange(CODE) == TOKEN


async def test_the_page_asks_for_its_files_by_version(service):
    """Discord's proxy keeps a file for hours: each update asks for the
    script and styles under a new ?v=, and every answer says check again."""
    from butterbot.features.activity import web as page_web

    stamp = page_web.version()
    async with TestClient(TestServer(build_app(service))) as client:
        for prefix in ("", "/.proxy"):
            page = await (await client.get(f"{prefix}/")).text()
            assert f"static/app.js?v={stamp}" in page
            assert f"static/style.css?v={stamp}" in page
            script = await client.get(f"{prefix}/static/app.js?v={stamp}")
            assert f"./discord-sdk.js?v={stamp}" in await script.text()
            style = await client.get(f"{prefix}/static/style.css?v={stamp}")
            assert style.status == 200
            assert style.headers["Cache-Control"] == "no-cache"
        api = await client.get("/api/config")
        assert api.headers["Cache-Control"] == "no-store"  # kept as it was
