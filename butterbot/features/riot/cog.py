"""/link: link a Riot account to your Discord account (decision 0010)."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.features.riot import rules
from butterbot.features.riot.service import LinkError, LinkService
from butterbot.features.riot.views import LinkPanel, StatsButton

logger = setup_logger("Riot")

REGIONS = ("na", "eu", "ap", "kr", "latam", "br")  # Valorant's; TFT finds its own


class Riot(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.links: LinkService = bot.riot_links

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(StatsButton)  # /profile's buttons, for good

    def _panel(self, user_id: int, link, note: str = "") -> LinkPanel:
        async def unlink() -> None:
            await self.links.unlink(user_id)
            logger.info(f"[RIOT] {user_id} unlinked")

        return LinkPanel(link, user_id, unlink, note)

    @app_commands.command(
        name="link",
        description="Link your Riot account: Valorant and TFT commands show it "
        "when you leave the name out.",
    )
    @app_commands.describe(
        name="Riot name (without the #tag); leave empty to see your link",
        tag="Riot tag (the part after #)",
        region="Valorant region (default: the account's own)",
    )
    @app_commands.choices(
        region=[app_commands.Choice(name=r.upper(), value=r) for r in REGIONS]
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def link(
        self,
        interaction: discord.Interaction,
        name: str | None = None,
        tag: str | None = None,
        region: app_commands.Choice[str] | None = None,
    ) -> None:
        user_id = interaction.user.id
        name, tag = rules.clean(name, tag)
        if not name and not tag:
            current = await self.links.get(user_id)
            await self._panel(user_id, current).open(interaction, ephemeral=True)
            return
        # Each game looks the account up: answer within Discord's 3 seconds.
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            linked = await self.links.link(
                user_id, name, tag, region.value if region else None
            )
        except LinkError as e:
            await refuse(interaction, str(e), "Couldn't link")
            return
        logger.info(f"[RIOT] {interaction.user} linked {linked.riot_id}")
        panel = self._panel(user_id, linked, "✅ Linked.")
        await panel.open(interaction, ephemeral=True)


async def setup(bot) -> None:
    await bot.add_cog(Riot(bot))
