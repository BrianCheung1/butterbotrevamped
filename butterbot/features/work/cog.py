"""/mine, /fish, /shop and /equip. Money moves through WorkService."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.features.economy.errors import EconomyError
from butterbot.features.work import rules
from butterbot.features.work.rules import WorkType
from butterbot.features.work.service import WorkService
from butterbot.features.work.views import (
    ShopView,
    WorkAgainView,
    WorkSessions,
    level_up_message,
    shop_pages,
    work_embed,
)
from utils.formatting import format_number

IN_BLACKJACK = "❌ You are in a Blackjack game! Please finish that first."


class Work(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: WorkService = bot.work
        self.sessions = WorkSessions()

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        original = getattr(error, "original", error)
        if not isinstance(original, EconomyError):
            return
        interaction.extras["error_handled"] = True
        if interaction.response.is_done():
            await interaction.followup.send(original.message)
        else:
            await interaction.response.send_message(original.message, ephemeral=True)

    # ---------------- Work ----------------

    @app_commands.command(name="mine", description="Mine ores for money")
    async def mine(self, interaction: discord.Interaction) -> None:
        await self._work(interaction, WorkType.MINING)

    @app_commands.command(name="fish", description="Fish for money")
    async def fish(self, interaction: discord.Interaction) -> None:
        await self._work(interaction, WorkType.FISHING)

    async def _work(self, interaction: discord.Interaction, kind: WorkType) -> None:
        user_id = interaction.user.id
        session = self.sessions.open[kind].get(user_id)
        if session is not None:
            await interaction.response.send_message(
                f"You are already {kind.value}. [Jump to session]({session.jump_url})",
                ephemeral=True,
            )
            return
        left = self.sessions.cooldown_left(user_id)
        if left:
            await interaction.response.send_message(
                f"⏳ You're on cooldown for another {left} seconds.", ephemeral=True
            )
            return

        await interaction.response.defer()
        result = await self.service.work(user_id, kind)
        if result.record.leveled_up:
            await interaction.followup.send(
                level_up_message(interaction.user, result), ephemeral=True
            )
        view = WorkAgainView(self.service, self.sessions, user_id, kind)
        view.message = await interaction.followup.send(
            embed=work_embed(interaction.user, result), view=view, wait=True
        )
        self.sessions.open[kind][user_id] = view.message

    # ---------------- Shop ----------------

    @app_commands.command(name="shop", description="Buy items from the shop.")
    @app_commands.describe(item="Item you want to buy")
    @app_commands.choices(
        item=[
            app_commands.Choice(name=data["name"], value=key)
            for key, data in rules.all_items()
        ]
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def shop(
        self,
        interaction: discord.Interaction,
        item: app_commands.Choice[str] | None = None,
    ) -> None:
        user_id = interaction.user.id
        if user_id in self.bot.active_blackjack_players:
            await interaction.response.send_message(IN_BLACKJACK, ephemeral=True)
            return
        await interaction.response.defer()

        if item is None:
            pages = shop_pages(await self.service.bank_level(user_id))
            await interaction.followup.send(
                embed=pages[0], view=ShopView(user_id, pages)
            )
            return

        bought = await self.service.buy(user_id, item.value)
        message = f"You bought **{bought.name}** for ${format_number(bought.price)}!"
        if rules.is_tool(bought.key):
            message += "\nUse the `/equip` command to equip it and gain its benefits."
        if bought.expires_at:
            relative = discord.utils.format_dt(bought.expires_at, style="R")
            message += f"\nYour buff expires {relative}"
        await interaction.followup.send(message)

    # ---------------- Equip ----------------

    @app_commands.command(name="equip", description="Equip a tool from your inventory")
    @app_commands.describe(tool_name="The name of the tool to equip")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def equip(self, interaction: discord.Interaction, tool_name: str) -> None:
        key = await self.service.equip(interaction.user.id, tool_name)
        await interaction.response.send_message(
            f"✅ Equipped `{rules.tool_display_name(key)}` as your "
            f"{rules.tool_type(key)}.",
            ephemeral=True,
        )

    @equip.autocomplete("tool_name")
    async def tool_name_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        tools = await self.service.owned_tools(interaction.user.id)
        return [
            app_commands.Choice(name=rules.tool_display_name(t), value=t)
            for t in tools
            if current.lower() in t.lower()
        ][:25]


async def setup(bot) -> None:
    await bot.add_cog(Work(bot))
