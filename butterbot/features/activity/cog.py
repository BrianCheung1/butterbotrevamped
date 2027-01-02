"""Butterbot's Discord Activity (decision 0019): a page that opens inside
Discord. This cog serves it on 127.0.0.1 while the bot runs; Tailscale Funnel
makes it reachable (deploy/README.md). Off until DISCORD_CLIENT_SECRET is set.
Its daily games (decision 0020) post a result card where they were played."""

import os

import discord
from aiohttp import web
from discord import app_commands
from discord.ext import commands

from butterbot.core import background, lookup, replies
from butterbot.core.logger import setup_logger
from butterbot.core.scheduling import is_live
from butterbot.features.activity import rules
from butterbot.features.activity.service import ActivityService
from butterbot.features.activity.web import build_app
from butterbot.features.dailygames import rules as games_rules
from butterbot.features.dailygames.blackjack_run import BlackjackRun
from butterbot.features.dailygames.views import Finished, ResultCard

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
        if secret:
            bot.daily_games.use_secret(secret)
        self.port = rules.port(os.getenv("ACTIVITY_PORT"))

    async def cog_load(self) -> None:
        if self.service is None:
            logger.info("Activity off: DISCORD_CLIENT_SECRET isn't set in .env")
            return
        if not is_live(self.bot):
            return  # tests: no server
        self.bot.add_view(ResultCard(self.play))  # old result cards' Play buttons
        app = build_app(self.service, self.bot.daily_games, self.members, self.announce)
        self.runner = web.AppRunner(app, access_log=None)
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

    def members(self, guild_id: int | None, user_id: int) -> set[int] | None:
        """A server's members who aren't bots, for its boards; None (everyone)
        outside a server, or when the player isn't in it."""
        guild = self.bot.get_guild(guild_id) if guild_id else None
        if guild is None or guild.get_member(user_id) is None:
            return None
        return {m.id for m in guild.members if not m.bot}

    async def announce(
        self,
        user_id: int,
        run: BlackjackRun,
        guild_id: int | None,
        channel_id: int | None,
    ) -> None:
        """Post the finished run in the channel it was played from, in the
        background so the page's answer doesn't wait on Discord."""
        background.run(
            self._announce(user_id, run, guild_id, channel_id),
            "Activity result card",
        )

    async def _announce(
        self,
        user_id: int,
        run: BlackjackRun,
        guild_id: int | None,
        channel_id: int | None,
    ) -> None:
        guild = self.bot.get_guild(guild_id) if guild_id else None
        member = guild.get_member(user_id) if guild else None
        if member is None or channel_id is None:
            return  # a DM, or not their server: nowhere to post
        try:
            channel = await lookup.find_channel(guild, channel_id)
        except lookup.LOOKUP_ERRORS:
            return
        if getattr(channel, "guild", None) != guild:
            return
        mine, theirs = (
            channel.permissions_for(guild.me),
            channel.permissions_for(member),
        )
        if not (theirs.view_channel and mine.view_channel and mine.send_messages):
            return
        games = self.bot.daily_games
        members = self.members(guild_id, user_id)
        done = Finished(
            user_id,
            run.chips,
            await games.place_on(run.day, user_id, members),
            await games.streak(user_id),
            late=run.day != games_rules.day_of(games.now()),
        )
        try:
            await channel.send(view=ResultCard(self.play, done))
        except discord.HTTPException as e:
            logger.info(f"Couldn't post a result card in {channel_id}: {e}")

    @app_commands.command(
        name="games",
        description="Open Butterbot's games: today's blackjack run and its leaderboards.",
    )
    async def games(self, interaction: discord.Interaction) -> None:
        await self.play(interaction)

    async def play(self, interaction: discord.Interaction) -> None:
        """Opens the Activity for whoever used /games or pressed Play."""
        if self.service is None:
            await replies.refuse(
                interaction, "The games aren't switched on yet. Ask the bot's owner."
            )
            return
        try:
            await interaction.response.launch_activity()
        except discord.HTTPException as e:
            # e.g. 50231: the Activity isn't on for this platform (phones are
            # ticked in the Developer Portal). Discord then drops the
            # interaction, so the refusal below usually can't arrive either.
            logger.info(f"Couldn't open the Activity for {interaction.user}: {e}")
            try:
                await replies.refuse(
                    interaction,
                    "The games can't open here. Try **/games** in a server "
                    "channel on the desktop app.",
                )
            except discord.NotFound:
                pass


async def setup(bot) -> None:
    await bot.add_cog(Activity(bot))
