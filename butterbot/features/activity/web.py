"""The Activity's web server (decision 0019): the page and its two API calls.
Discord loads it through its proxy, which Tailscale Funnel forwards to
127.0.0.1; the proxy puts `/.proxy` in front of the page's own requests, so
each route answers with and without it."""

import hashlib
from collections.abc import Awaitable, Callable
from pathlib import Path

from aiohttp import web

from butterbot.core.logger import setup_logger
from butterbot.features.activity import rules
from butterbot.features.activity.service import ActivityService, Busy, SignInFailed
from butterbot.features.dailygames.blackjack_run import BlackjackRun, Refused
from butterbot.features.dailygames.service import PERIODS, DailyGamesService

logger = setup_logger("Activity")

STATIC = Path(__file__).parent / "static"
NO_STORE = {"Cache-Control": "no-store"}
BUSY = {"error": "busy"}  # the page says to try again in a minute
# Discord's proxy keeps files for hours unless told not to, so every file is
# checked again each time, and the page asks for its script and styles by a
# version (a hash of the files) that changes with each update.
PAGE = {"Cache-Control": "no-cache"}


def version() -> str:
    """A short hash of the page's files: it changes whenever one does."""
    digest = hashlib.sha256()
    for path in sorted(STATIC.iterdir()):
        if path.is_file():
            digest.update(path.name.encode() + path.read_bytes())
    return digest.hexdigest()[:12]


def stamped(text: str, names: tuple[str, ...], stamp: str) -> str:
    """`text` with each file name asked for with ?v=stamp."""
    for name in names:
        text = text.replace(f'{name}"', f'{name}?v={stamp}"')
    return text


@web.middleware
async def check_again(request: web.Request, handler) -> web.StreamResponse:
    response = await handler(request)
    response.headers.setdefault("Cache-Control", "no-cache")
    return response


# Who's on a server's boards: (guild id, the player) -> its members, or None
# for everyone (no server, or the player isn't in it).
Members = Callable[[int | None, int], set[int] | None]
# Tells the channel a run finished: (player, the run, guild id, channel id).
Announce = Callable[[int, BlackjackRun, int | None, int | None], Awaitable[None]]


def build_app(
    service: ActivityService,
    games: DailyGamesService | None = None,
    members: Members = lambda guild_id, user_id: None,
    announce: Announce | None = None,
) -> web.Application:
    app = web.Application(client_max_size=rules.MAX_BODY, middlewares=[check_again])
    stamp = version()
    index = stamped(
        (STATIC / "index.html").read_text(encoding="utf-8"),
        ("static/app.js", "static/style.css"),
        stamp,
    )
    script = stamped(
        (STATIC / "app.js").read_text(encoding="utf-8"), ("./discord-sdk.js",), stamp
    )

    def signed_out() -> web.Response:
        return web.json_response({"error": "sign-in"}, status=401, headers=NO_STORE)

    async def player(request: web.Request) -> tuple[int, str] | web.Response:
        """Who's asking, from their token, or the answer to send instead."""
        access = rules.bearer(request.headers.get("Authorization"))
        if access is None:
            return signed_out()
        try:
            return await service.who(access)
        except Busy:
            return web.json_response(BUSY, status=429, headers=NO_STORE)
        except SignInFailed as e:
            logger.info(f"Token refused: {e}")
            return signed_out()

    async def daily_state(user_id: int, guild_id: int | None) -> dict:
        run = await games.blackjack(user_id)
        on_board = members(guild_id, user_id)
        return {
            "run": run.shown(),
            "boards": {
                period: await games.board(period, on_board, user_id)
                for period in PERIODS
            },
            "streak": await games.streak(user_id),
            "server": on_board is not None,
        }

    async def daily(request: web.Request) -> web.Response:
        who = await player(request)
        if isinstance(who, web.Response):
            return who
        guild_id = rules.snowflake(request.query.get("guild"))
        state = await daily_state(who[0], guild_id)
        return web.json_response(state, headers=NO_STORE)

    async def blackjack(request: web.Request) -> web.Response:
        who = await player(request)
        if isinstance(who, web.Response):
            return who
        user_id, name = who
        try:
            body = await request.json()
        except ValueError:
            body = None
        body = body if isinstance(body, dict) else {}
        guild_id = rules.snowflake(body.get("guild"))
        try:
            played = await games.play(user_id, name, body.get("action"))
        except Refused as e:
            return web.json_response({"error": str(e)}, status=400, headers=NO_STORE)
        if played.finished and announce is not None:
            channel_id = rules.snowflake(body.get("channel"))
            await announce(user_id, played.run, guild_id, channel_id)
        state = await daily_state(user_id, guild_id)
        return web.json_response(state, headers=NO_STORE)

    async def page(request: web.Request) -> web.Response:
        return web.Response(text=index, content_type="text/html", headers=PAGE)

    async def app_script(request: web.Request) -> web.Response:
        return web.Response(text=script, content_type="text/javascript", headers=PAGE)

    async def config(request: web.Request) -> web.Response:
        client_id = service.client_id()
        if client_id is None:
            return web.json_response(
                {"error": "starting"}, status=503, headers=NO_STORE
            )
        return web.json_response({"client_id": str(client_id)}, headers=NO_STORE)

    async def token(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except ValueError:
            body = None
        code = body.get("code") if isinstance(body, dict) else None
        try:
            access = await service.exchange(code)
        except Busy:
            return web.json_response(BUSY, status=429, headers=NO_STORE)
        except SignInFailed as e:
            logger.info(f"Sign-in refused: {e}")
            return web.json_response({"error": "sign-in"}, status=401, headers=NO_STORE)
        return web.json_response({"access_token": access}, headers=NO_STORE)

    async def me(request: web.Request) -> web.Response:
        access = rules.bearer(request.headers.get("Authorization"))
        if access is None:
            return web.json_response({"error": "sign-in"}, status=401, headers=NO_STORE)
        try:
            found = await service.me(access)
        except Busy:
            return web.json_response(BUSY, status=429, headers=NO_STORE)
        except SignInFailed as e:
            logger.info(f"Token refused: {e}")
            return web.json_response({"error": "sign-in"}, status=401, headers=NO_STORE)
        return web.json_response(found.as_json(), headers=NO_STORE)

    for prefix in ("", "/.proxy"):
        app.router.add_get(f"{prefix}/", page)
        app.router.add_get(f"{prefix}/api/config", config)
        app.router.add_post(f"{prefix}/api/token", token)
        app.router.add_get(f"{prefix}/api/me", me)
        if games is not None:
            app.router.add_get(f"{prefix}/api/daily", daily)
            app.router.add_post(f"{prefix}/api/blackjack", blackjack)
        app.router.add_get(f"{prefix}/static/app.js", app_script)  # stamped
        app.router.add_static(f"{prefix}/static", STATIC, append_version=False)
    return app
