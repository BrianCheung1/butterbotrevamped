"""/movie add|list|remove: each server's shared list of movies to watch."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.logger import setup_logger
from butterbot.features.movies.api import (
    MovieNotFound,
    MoviesError,
    MoviesNotConfigured,
    OmdbClient,
    imdb_link,
)
from butterbot.features.movies.repository import MovieRepository
from butterbot.features.movies.views import (
    MovieListView,
    PickerView,
    results_embed,
)

logger = setup_logger("Movies")


def error_text(error: MoviesError, query: str = "") -> str:
    if isinstance(error, MoviesNotConfigured):
        return "Movie search isn't set up on this bot yet."
    if isinstance(error, MovieNotFound):
        return f"No movies found for **{query}**." if query else "Movie not found."
    reason = str(error).lower()
    if "limit" in reason:
        return "The bot has used up today's movie searches. Try again tomorrow."
    if "key" in reason:
        return (
            "Movie search is set up with an invalid key. Ask the bot owner to fix it."
        )
    return "The movie database isn't responding. Try again later."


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
            movie.title,
            movie.imdb_id,
            movie.link,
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
            await interaction.followup.send(
                embed=embeds.error_embed(error_text(e, title))
            )
            return
        if not results:
            await interaction.followup.send(
                embed=embeds.error_embed(f"No movies found for **{title}**.")
            )
            return
        view = PickerView(
            interaction.user.id, title, results, self.api.details, self._save
        )
        view.message = await interaction.followup.send(
            embed=results_embed(title, results), view=view, wait=True
        )

    @group.command(name="list", description="List all movies added to the server.")
    async def list_movies(self, interaction: discord.Interaction) -> None:
        movies = await self.repo.for_guild(interaction.guild_id)
        view = MovieListView(movies, interaction.guild.name, interaction)
        await interaction.response.send_message(embed=view.generate_embed(), view=view)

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
        name="remove",
        description="Remove a movie you added (mods can remove any).",
        extras={"only": "Mods or whoever added it"},
    )
    @app_commands.describe(title="The movie to remove")
    @app_commands.autocomplete(title=saved_autocomplete)
    async def remove(self, interaction: discord.Interaction, title: str) -> None:
        # Picking from autocomplete sends the IMDb id; typing sends the title.
        movies = await self.repo.for_guild(interaction.guild_id)
        wanted = title.strip().lower()
        movie = next((m for m in movies if m.imdb_id == title.strip()), None) or next(
            (m for m in movies if m.title.lower() == wanted), None
        )
        if movie is None:
            await interaction.response.send_message(
                embed=embeds.error_embed("That movie isn't on this server's list."),
                ephemeral=True,
            )
            return
        if movie.added_by_id != interaction.user.id and not is_owner_or_mod_check(
            interaction
        ):
            await interaction.response.send_message(
                embed=embeds.error_embed(
                    f"Only {movie.added_by_name} (who added it) or a mod can remove "
                    f"**{movie.title}**."
                ),
                ephemeral=True,
            )
            return
        await self.repo.remove(interaction.guild_id, movie.imdb_id)
        logger.info(f"[MOVIE] {interaction.user.id} removed {movie.imdb_id}")
        await interaction.response.send_message(
            embed=embeds.success(
                "Movie removed",
                description=f"**[{movie.title}]({imdb_link(movie.imdb_id)})** "
                "is off the list.",
            )
        )


async def setup(bot) -> None:
    await bot.add_cog(Movies(bot))
