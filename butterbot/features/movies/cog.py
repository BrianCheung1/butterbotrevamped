"""/movie add|list: each server's watch list (decision 0012)."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.features.movies.api import MoviesError, OmdbClient
from butterbot.features.movies.repository import MovieRepository
from butterbot.features.movies.views import MovieHub, MoviePicker, error_text

logger = setup_logger("Movies")


class Movies(commands.Cog):
    group = app_commands.Group(
        name="movie",
        description="The server's list of movies to watch",
        guild_only=True,
    )

    def __init__(self, bot) -> None:
        self.bot = bot
        self.api = OmdbClient()
        self.repo = MovieRepository(bot.database)

    async def cog_load(self) -> None:
        if not self.api.configured:
            logger.warning("OMDBAPI_KEY is not set; /movie add will say so.")

    async def cog_unload(self) -> None:
        await self.api.close()

    async def _save(self, interaction: discord.Interaction, movie) -> bool:
        added = await self.repo.add(
            interaction.guild_id,
            movie,
            interaction.user.id,
            interaction.user.display_name,
        )
        if added:
            logger.info(
                f"[MOVIE] {interaction.user.id} added {movie.title} "
                f"({movie.imdb_id}) in {interaction.guild_id}"
            )
        return added

    @group.command(name="add", description="Search for a movie and add it to the list.")
    @app_commands.describe(title="The movie title to search for")
    async def add(
        self, interaction: discord.Interaction, title: app_commands.Range[str, 1, 100]
    ) -> None:
        await interaction.response.defer()
        try:
            results = await self.api.search(title)
        except MoviesError as e:
            await refuse(interaction, error_text(e, title))
            return
        if not results:
            await refuse(interaction, f"No movies found for **{title}**.")
            return
        await MoviePicker(
            interaction.user.id, title, results, self.api.details, self._save
        ).open(interaction)

    async def saved_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        try:
            rows = await self.repo.search_titles(interaction.guild_id, current)
        except Exception as e:  # autocomplete must never raise
            logger.warning(f"Movie autocomplete failed: {e}")
            return []
        return [
            app_commands.Choice(name=title[:100], value=imdb_id)
            for title, imdb_id in rows
        ]

    @group.command(
        name="list",
        description="The server's watch list: mark movies watched, rate them, "
        "pick one for tonight.",
    )
    @app_commands.describe(title="Open one movie's card")
    @app_commands.autocomplete(title=saved_autocomplete)
    async def list_movies(
        self, interaction: discord.Interaction, title: str | None = None
    ) -> None:
        movies = await self.repo.for_guild(interaction.guild_id)
        hub = MovieHub(self.repo, self.api.details, movies, interaction)
        if title:
            # Picking from autocomplete sends the IMDb id; typing sends the title.
            wanted = title.strip()
            movie = next((m for m in movies if m.imdb_id == wanted), None) or next(
                (m for m in movies if m.title.lower() == wanted.lower()), None
            )
            if movie is None:
                await refuse(
                    interaction,
                    f"**{wanted}** isn't on this server's list. Add it with "
                    "`/movie add`.",
                )
                return
            if movie.details is None:
                await interaction.response.defer()  # OMDb can take a few seconds
            await hub.load(movie.imdb_id)
        await hub.open(interaction)


async def setup(bot) -> None:
    await bot.add_cog(Movies(bot))
