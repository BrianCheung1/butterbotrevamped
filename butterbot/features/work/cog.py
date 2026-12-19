"""/mine, /fish, /shop and /equip. Money moves through WorkService."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.embeds import Icon
from butterbot.core.replies import refuse
from butterbot.features.economy.hints import EconomyRefusals
from butterbot.features.economy.rules import IN_BLACKJACK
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


class Work(EconomyRefusals, commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.service: WorkService = bot.work
        self.sessions = WorkSessions()

    # ---------------- Work ----------------

    @app_commands.command(name="mine", description="Mine ores for money.")
    async def mine(self, interaction: discord.Interaction) -> None:
        await self._work(interaction, WorkType.MINING)

    @app_commands.command(name="fish", description="Fish for money.")
    async def fish(self, interaction: discord.Interaction) -> None:
        await self._work(interaction, WorkType.FISHING)

    async def _work(self, interaction: discord.Interaction, kind: WorkType) -> None:
        user_id = interaction.user.id
        session = self.sessions.open[kind].get(user_id)
        if session is not None or (kind, user_id) in self.sessions.starting:
            where = (
                f"[Jump to your session]({session.jump_url})"
                if session is not None
                else "Your session is starting."
            )
            await interaction.response.send_message(
                embed=embeds.warning(f"You're already {kind.value}", description=where),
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

        # Held from here until the session is open, so a second /mine sent
        # while this one waits on Discord can't open a second session.
        self.sessions.starting.add((kind, user_id))
        try:
            await interaction.response.defer()
            result = await self.service.work(user_id, kind)
            view = WorkAgainView(self.service, self.sessions, user_id, kind)
            # The result first: the first follow-up replaces the public
            # "thinking...", so a private level-up sent first would be public.
            view.message = await interaction.followup.send(
                embed=work_embed(interaction.user, result), view=view, wait=True
            )
            self.sessions.open[kind][user_id] = view.message
        finally:
            self.sessions.starting.discard((kind, user_id))
        if result.record.leveled_up:
            await interaction.followup.send(
                embed=level_up_embed(interaction.user, result), ephemeral=True
            )

    # ---------------- Shop ----------------

    @app_commands.command(name="shop", description="Buy items from the shop.")
    @app_commands.describe(item="The item to buy; leave empty to browse")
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
            await refuse(interaction, IN_BLACKJACK)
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
            await view.open(interaction)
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

    @app_commands.command(name="equip", description="Equip a tool you own.")
    @app_commands.describe(tool="The tool to equip; leave empty to pick from a list")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def equip(
        self, interaction: discord.Interaction, tool: str | None = None
    ) -> None:
        user_id = interaction.user.id
        if tool:
            key = await self.service.equip(user_id, tool)
            await interaction.response.send_message(
                embed=equip_embed(key), ephemeral=True
            )
            return
        state = await self.service.shop_state(user_id)
        if not state.owned:
            await refuse(
                interaction,
                "You have no tools to equip. Buy one in `/shop`."
                if not state.equipped
                else "Your only tools are already equipped. Buy more in `/shop`.",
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

    @equip.autocomplete("tool")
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
