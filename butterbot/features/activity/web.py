"""The Activity's web server (decision 0019): the page and its two API calls.
Discord loads it through its proxy, which Tailscale Funnel forwards to
127.0.0.1; the proxy puts `/.proxy` in front of the page's own requests, so
each route answers with and without it."""

from pathlib import Path

from aiohttp import web

from butterbot.core.logger import setup_logger
from butterbot.features.activity import rules
from butterbot.features.activity.service import ActivityService, Busy, SignInFailed

logger = setup_logger("Activity")

STATIC = Path(__file__).parent / "static"
NO_STORE = {"Cache-Control": "no-store"}
BUSY = {"error": "busy"}  # the page says to try again in a minute
# The page's files are loaded again after an update (the bot restarts with it)
PAGE = {"Cache-Control": "no-cache"}


def build_app(service: ActivityService) -> web.Application:
    app = web.Application(client_max_size=rules.MAX_BODY)

    async def page(request: web.Request) -> web.StreamResponse:
        return web.FileResponse(STATIC / "index.html", headers=PAGE)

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
        app.router.add_static(f"{prefix}/static", STATIC, append_version=False)
    return app
