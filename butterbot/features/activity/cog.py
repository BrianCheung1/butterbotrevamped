"""Butterbot's Discord Activity (decision 0019): a page that opens inside
Discord. This cog serves it on 127.0.0.1 while the bot runs; Tailscale Funnel
makes it reachable (deploy/README.md). Off until DISCORD_CLIENT_SECRET is set."""

import os

from aiohttp import web
from discord.ext import commands

from butterbot.core.logger import setup_logger
from butterbot.core.scheduling import is_live
from butterbot.features.activity import rules
from butterbot.features.activity.service import ActivityService
from butterbot.features.activity.web import build_app

logger = setup_logger("Activity")


class Activity(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.runner: web.AppRunner | None = None
        secret = (os.getenv("DISCORD_CLIENT_SECRET") or "").strip()
        self.service = (
            ActivityService(bot.economy, lambda: bot.application_id, secret)
            if secret
            else None
        )
        self.port = rules.port(os.getenv("ACTIVITY_PORT"))

    async def cog_load(self) -> None:
        if self.service is None:
            logger.info("Activity off: DISCORD_CLIENT_SECRET isn't set in .env")
            return
        if not is_live(self.bot):
            return  # tests: no server
        self.runner = web.AppRunner(build_app(self.service), access_log=None)
        await self.runner.setup()
        try:
            await web.TCPSite(self.runner, "127.0.0.1", self.port).start()
        except OSError as e:  # the port is taken: the bot runs on without it
            logger.error(f"Activity off: port {self.port} is in use ({e})")
            await self.runner.cleanup()
            self.runner = None
            return
        logger.info(f"Activity page on 127.0.0.1:{self.port}")

    async def cog_unload(self) -> None:
        if self.runner is not None:
            await self.runner.cleanup()
        if self.service is not None:
            await self.service.close()


async def setup(bot) -> None:
    await bot.add_cog(Activity(bot))
