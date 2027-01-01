"""/stats, /profile, /leaderboard, and the daily leaderboard post at midnight UTC."""

import datetime

import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import lasting as lasting_screens
from butterbot.core.layout import Post, Still
from butterbot.core.logger import setup_logger
from butterbot.core.lookup import LOOKUP_ERRORS, find_postable
from butterbot.core.pagination import forget, lasting
from butterbot.core.replies import refuse
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.features.channels import rules as channel_rules
from butterbot.features.riot.views import stats_buttons
from butterbot.features.stats.profile import ProfileData, profile_card
from butterbot.features.stats.repository import StatsRepository
from butterbot.features.stats.views import (
    BOARD_CHOICES,
    BOARD_KEY,
    LIST_KEY,
    OVERVIEW,
    Page,
    StatsScreen,
    game_stats_page,
    heist_steal_page,
    lasting_board,
    leaderboard_post,
    load_all,
    lottery_stats_page,
    read_list_state,
    records_page,
    work_stats_page,
)

logger = setup_logger("Leaderboard")

# Right-click menus work wherever /profile and /stats do.
EVERYWHERE_INSTALLS = app_commands.AppInstallationType(guild=True, user=True)
EVERYWHERE_CONTEXTS = app_commands.AppCommandContext(
    guild=True, dm_channel=True, private_channel=True
)


def human_ids(guild: discord.Guild | None) -> set[int] | None:
    """The server's members who aren't bots, or None outside a server."""
    if guild is None:
        return None
    return {m.id for m in guild.members if not m.bot}


class Stats(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.repo: StatsRepository = bot.stats
        # Right-click a member, Apps: the same as /profile and /stats on them.
        self.menus = [
            app_commands.ContextMenu(
                name="View profile",
                callback=self.profile_menu,
                allowed_installs=EVERYWHERE_INSTALLS,
                allowed_contexts=EVERYWHERE_CONTEXTS,
            ),
            app_commands.ContextMenu(
                name="Stats",
                callback=self.stats_menu,
                allowed_installs=EVERYWHERE_INSTALLS,
                allowed_contexts=EVERYWHERE_CONTEXTS,
            ),
            # Their linked Riot account's Valorant stats (/link).
            app_commands.ContextMenu(
                name="Valorant stats",
                callback=self.valorant_menu,
                allowed_installs=EVERYWHERE_INSTALLS,
                allowed_contexts=EVERYWHERE_CONTEXTS,
            ),
        ]

    async def cog_load(self) -> None:
        for menu in self.menus:
            self.bot.tree.add_command(menu)

    async def cog_unload(self) -> None:
        for menu in self.menus:
            self.bot.tree.remove_command(menu.name, type=menu.type)

    async def valorant_menu(
        self, interaction: discord.Interaction, user: discord.User
    ) -> None:
        who = f"**{user.display_name}**"
        links = self.bot.riot_links
        if problem := await links.open("valorant", interaction, user.id, who):
            await refuse(interaction, problem)

    async def profile_menu(
        self, interaction: discord.Interaction, user: discord.User
    ) -> None:
        await self.profile.callback(self, interaction, user)

    async def stats_menu(self, interaction: discord.Interaction, user: discord.User):
        await self.stats.callback(self, interaction, user, None)

    @app_commands.command(
        name="stats", description="Check your stats or someone else's."
    )
    @app_commands.describe(
        user="Whose stats to check; leave empty for yours",
        page="Which page to open first",
    )
    @app_commands.choices(
        page=[
            app_commands.Choice(name="Games", value="game"),
            app_commands.Choice(name="Records", value="records"),
            app_commands.Choice(name="Heists & steals", value="heist"),
            app_commands.Choice(name="Lottery", value="lottery"),
            app_commands.Choice(name="Work", value="work"),
        ]
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def stats(
        self,
        interaction: discord.Interaction,
        user: discord.User | None = None,
        page: app_commands.Choice[str] | None = None,
    ) -> None:
        user = user or interaction.user
        if user.bot:
            await refuse(interaction, "Bots don't have stats. Try a player.")
            return

        async def build(show: str) -> Page:
            if show == "records":
                return records_page(
                    await self.repo.records(user.id),
                    await self.repo.game_stats(user.id),
                    await self.repo.heist_stats(user.id),
                )
            if show == "heist":
                return heist_steal_page(
                    await self.repo.heist_stats(user.id),
                    await self.repo.steal_stats(user.id),
                    user.display_name,
                )
            if show == "lottery":
                return lottery_stats_page(await self.repo.lottery_stats(user.id))
            if show == "work":
                return work_stats_page(
                    await self.repo.work_stats(user.id),
                    await self.repo.equipped(user.id),
                )
            return game_stats_page(await self.repo.game_stats(user.id))

        show = page.value if page is not None else "game"
        screen = StatsScreen(interaction.user.id, user, show, build)
        await screen.load()
        await screen.open(interaction)

    @app_commands.command(
        name="profile", description="See someone's profile card, or your own."
    )
    @app_commands.describe(user="Whose profile to see; leave empty for yours")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def profile(
        self, interaction: discord.Interaction, user: discord.User | None = None
    ) -> None:
        user = user or interaction.user
        if user.bot:
            await refuse(interaction, "Bots don't have profiles. Try a player.")
            return
        # Eight leaderboards take a moment on a big database.
        await interaction.response.defer()
        # A user-installed command can run in a server the bot isn't in. Its
        # members aren't known there, so rank against everyone instead.
        guild = interaction.guild
        if guild is not None and self.bot.get_guild(guild.id) is None:
            guild = None
        members = human_ids(guild)

        async def board(kind: str) -> list[dict]:
            return await self.repo.leaderboard(kind, members)

        owned, _ = await self.bot.economy.repo.titles(user.id)
        data = ProfileData(
            money=await self.bot.economy.profile(user.id),
            work=await self.repo.work_stats(user.id),
            titles_owned=owned,
            boards=await load_all(board),
            riot=await self.bot.riot_links.get(user.id),
        )
        card = profile_card(user, data, in_server=members is not None)
        # A linked player's stats buttons last for good, so the card stays a Post.
        view = Post(card, stats_buttons(data.riot)) if data.riot else Still(card)
        await interaction.followup.send(view=view)


class Leaderboard(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.repo: StatsRepository = bot.stats

    async def cog_load(self) -> None:
        lasting(self.bot, BOARD_KEY, self._render)
        lasting_screens.register(self.bot, LIST_KEY, self._list_page)
        start_jobs(self.bot, self.daily_post)

    async def _render(self, interaction: discord.Interaction, kind: str, page: int):
        return await self._lasting_page(interaction.guild, kind, page)

    async def _lasting_page(self, guild, kind: str, page: int):
        """A page of the daily post, drawn from the boards as they are now."""
        if kind not in BOARD_CHOICES:
            kind = OVERVIEW
        boards, _ = await self._load(kind, guild)
        return lasting_board(kind, boards, guild, page)

    def cog_unload(self) -> None:
        forget(BOARD_KEY)
        lasting_screens.forget(LIST_KEY)
        self.daily_post.cancel()

    @app_commands.command(name="leaderboard", description="See the leaderboards.")
    @app_commands.choices(
        board=[
            app_commands.Choice(name="Balance", value="balance"),
            app_commands.Choice(name="Mining level", value="mining_level"),
            app_commands.Choice(name="Fishing level", value="fishing_level"),
            app_commands.Choice(name="Bank balance", value="bank_balance"),
            app_commands.Choice(name="Gambling profit", value="gambling_profit"),
            app_commands.Choice(name="Biggest win", value="biggest_win"),
            app_commands.Choice(name="Longest win streak", value="best_win_streak"),
            app_commands.Choice(name="Lottery winnings", value="lottery_winnings"),
        ]
    )
    @app_commands.describe(board="Open one board directly; leave empty for an overview")
    async def leaderboard(
        self,
        interaction: discord.Interaction,
        board: app_commands.Choice[str] | None = None,
    ) -> None:
        await interaction.response.defer()
        kind = board.value if board else OVERVIEW
        boards, load = await self._load(kind, interaction.guild)
        await interaction.followup.send(
            view=leaderboard_post(
                kind, boards, interaction.guild, 0, interaction.user.id
            )
        )

    async def _list_page(self, interaction: discord.Interaction, owner: int, state):
        """A click on /leaderboard, maybe after a restart."""
        kind, page = read_list_state(state)
        boards, _ = await self._load(kind, interaction.guild)
        return leaderboard_post(kind, boards, interaction.guild, page, owner)

    async def _load(self, kind: str, guild: discord.Guild | None):
        """(the boards `kind` shows, by key; a loader for more of this
        server's boards)."""

        async def load(board: str) -> list[dict]:
            # The members as they are now: the panel can stay open for days.
            return await self.repo.leaderboard(board, human_ids(guild))

        boards = await load_all(load) if kind == OVERVIEW else {kind: await load(kind)}
        return boards, load

    @tasks.loop(time=datetime.time(0, 0, tzinfo=datetime.UTC))
    @keep_running
    async def daily_post(self) -> None:
        """Posts the daily leaderboards to each server's announcements channel."""
        for guild in self.bot.guilds:
            channel_id = await self.bot.channels.repo.get(
                guild.id, channel_rules.LEADERBOARDS
            )
            if not channel_id or not await self.bot.channels.wants(
                guild.id, channel_rules.LEADERBOARDS, channel_rules.SERVER_BOARDS
            ):
                continue
            try:
                channel = await find_postable(guild, channel_id)
            except LOOKUP_ERRORS as e:  # deleted, or hidden from the bot
                logger.warning(
                    f"Leaderboard channel {channel_id} in {guild.id} can't be "
                    f"posted in: {e}"
                )
                continue
            # One message; anyone can switch boards and pages, for good.
            post = await self._lasting_page(guild, OVERVIEW, 0)
            try:
                await channel.send(view=post)
            except discord.HTTPException as e:
                logger.error(
                    f"Failed to send leaderboard to channel {channel_id} "
                    f"in guild {guild.id}: {e}"
                )
        logger.info("Daily leaderboard sent.")

    @daily_post.before_loop
    async def _wait_until_ready(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot) -> None:
    await bot.add_cog(Stats(bot))
    await bot.add_cog(Leaderboard(bot))
