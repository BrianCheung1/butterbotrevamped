"""/mine, /fish, /shop and /equip. Money moves through WorkService."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.embeds import Icon, error_embed
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import refusal_embed
from butterbot.features.work import rules
from butterbot.features.work.rules import WorkType
from butterbot.features.work.service import WorkService
from butterbot.features.work.shop import EquipNowView, EquipPickerView, ShopView
from butterbot.features.work.views import (
    WorkAgainView,
    WorkSessions,
    equip_embed,
    level_up_embed,
    purchase_embed,
    work_embed,
)

IN_BLACKJACK = "You're in a Blackjack game! Finish that first."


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
        embed = await refusal_embed(
            self.bot.economy.repo, interaction.user.id, original
        )
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)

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
                embed=embeds.warning(
                    f"You're already {kind.value}",
                    description=f"[Jump to your session]({session.jump_url})",
                ),
                ephemeral=True,
            )
            return
        left = self.sessions.cooldown_left(user_id)
        if left:
            ready = self.sessions.ready_at(user_id)
            await interaction.response.send_message(
                embed=embeds.warning(
                    "On cooldown",
                    description=f"{embeds.Icon.TIME} You can work again "
                    f"{embeds.relative(ready)}.",
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        result = await self.service.work(user_id, kind)
        if result.record.leveled_up:
            await interaction.followup.send(
                embed=level_up_embed(interaction.user, result), ephemeral=True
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
            await interaction.response.send_message(
                embed=error_embed(IN_BLACKJACK), ephemeral=True
            )
            return
        await interaction.response.defer()

        if item is None:
            view = ShopView(
                self.service,
                interaction.user,
                await self.service.shop_state(user_id),
                busy=lambda uid: (
                    IN_BLACKJACK if uid in self.bot.active_blackjack_players else None
                ),
            )
            view.message = await interaction.followup.send(
                embed=view.embed(), view=view, wait=True
            )
            return

        bought = await self.service.buy(user_id, item.value)
        wallet = await self.bot.economy.wallet(user_id)
        embed = purchase_embed(interaction.user, bought, wallet)
        if rules.is_tool(bought.key):
            view = EquipNowView(self.service, user_id, bought.key)
            view.message = await interaction.followup.send(
                embed=embed, view=view, wait=True
            )
        else:
            await interaction.followup.send(embed=embed)

    # ---------------- Equip ----------------

    @app_commands.command(name="equip", description="Equip a tool from your inventory")
    @app_commands.describe(
        tool_name="The tool to equip; leave empty to pick from a list"
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def equip(
        self, interaction: discord.Interaction, tool_name: str | None = None
    ) -> None:
        user_id = interaction.user.id
        if tool_name:
            key = await self.service.equip(user_id, tool_name)
            await interaction.response.send_message(
                embed=equip_embed(key), ephemeral=True
            )
            return
        state = await self.service.shop_state(user_id)
        if not state.owned:
            await interaction.response.send_message(
                embed=error_embed(
                    "You have no tools to equip. Buy one in `/shop`."
                    if not state.equipped
                    else "Your only tools are already equipped. Buy more in `/shop`."
                ),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=embeds.info(
                f"{Icon.TOOL} Equip a tool",
                description="Pick a tool from your inventory.",
            ),
            view=EquipPickerView(self.service, user_id, state),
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
