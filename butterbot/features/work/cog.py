"""/mine, /fish, /shop and /equip. Money moves through WorkService."""

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core import embeds
from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.features.economy import titles
from butterbot.features.economy.hints import EconomyRefusals
from butterbot.features.economy.rules import IN_BLACKJACK
from butterbot.features.economy.views import NO_TITLE, TitleChooser
from butterbot.features.work import rules
from butterbot.features.work.rules import WorkType
from butterbot.features.work.service import WorkService
from butterbot.features.work.shop import EquipNowView, EquipPickerView, ShopView
from butterbot.features.work.views import (
    WorkAgainView,
    WorkSessions,
    already_working,
    answer_first,
    equip_embed,
    level_up_embed,
    purchase_embed,
    work_embed,
)

logger = setup_logger("Work")

TITLE_PREFIX = "title:"  # /equip menu values that are titles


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
        # One session at a time, mining or fishing: two at once doubled the pay.
        # The same kind points back to it (a button: easier to hit than a link);
        # the other kind ends it, unless it waits on a captcha.
        busy = self.sessions.working(user_id)
        if busy is not None and (busy.kind is kind or busy.correct_color):
            card = already_working if busy.kind is kind else answer_first
            await interaction.response.send_message(
                view=card(busy.kind, busy.message.jump_url), ephemeral=True
            )
            return
        if self.sessions.starting_kind(user_id) is not None:
            await refuse(
                interaction, "Your session is starting. Try again in a moment."
            )
            return
        if busy is not None:
            await busy.end(f"You switched to `/{kind.command}`.")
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
            self.sessions.open[kind][user_id] = view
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

    @app_commands.command(
        name="equip", description="Equip a tool, or choose the title next to your name."
    )
    @app_commands.describe(
        item="A tool or a title; leave empty to pick from a list (Tools and Title tabs)"
    )
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def equip(
        self, interaction: discord.Interaction, item: str | None = None
    ) -> None:
        user_id = interaction.user.id
        economy = self.bot.economy
        owned, shown = await economy.repo.titles(user_id)
        title = TitleChooser(economy, user_id, owned, shown)
        if item:
            key = title_key(item)
            if key is None:  # not a title: a tool
                key = await self.service.equip(user_id, item)
                await interaction.response.send_message(
                    embed=equip_embed(key), ephemeral=True
                )
                return
            if key != NO_TITLE and key not in owned:
                await refuse(
                    interaction,
                    "You don't own that title. Buy titles in `/shop` → Titles.",
                )
                return
            notice = await title.pick(key)
            await interaction.response.send_message(
                embed=embeds.success("Title chosen", description=notice.text),
                ephemeral=True,
            )
            return
        state = await self.service.shop_state(user_id)
        # Nothing to do with tools (none, or all equipped) but a title to pick:
        # open on the Title tab.
        tab = "title" if owned and not state.owned else "tools"
        picker = EquipPickerView(self.service, user_id, state, title, tab)
        await picker.open(interaction, ephemeral=True)

    @equip.autocomplete("item")
    async def item_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """Your tools, then your titles (and No title)."""
        user_id = interaction.user.id
        typed = current.lower()
        try:
            tools = await self.service.owned_tools(user_id)
            owned, _ = await self.bot.economy.repo.titles(user_id)
        except Exception as e:  # autocomplete must never raise
            logger.warning(f"Equip autocomplete failed: {e}")
            return []
        choices = [
            app_commands.Choice(name=f"🛠️ {rules.tool_display_name(t)}", value=t)
            for t in tools
            if typed in rules.tool_display_name(t).lower()
        ]
        choices += [
            app_commands.Choice(
                name=f"{t.emoji} {t.name} (title)", value=f"{TITLE_PREFIX}{t.key}"
            )
            for t in titles.TITLES.values()
            if t.key in owned and typed in f"{t.name} title".lower()
        ]
        if owned and typed in "no title":
            choices.append(
                app_commands.Choice(
                    name="🚫 No title", value=f"{TITLE_PREFIX}{NO_TITLE}"
                )
            )
        return choices[:25]


def title_key(item: str) -> str | None:
    """The title (or NO_TITLE) an /equip item names: a menu pick
    ("title:hustler") or a typed name ("Hustler", "no title"); None for a tool."""
    text = item.strip()
    if text.startswith(TITLE_PREFIX):
        return text.removeprefix(TITLE_PREFIX)
    plain = text.lower().removesuffix("(title)").strip()
    if plain in ("no title", "none"):
        return NO_TITLE
    for t in titles.TITLES.values():
        if plain in (t.key, t.name.lower()):
            return t.key
    return None


async def setup(bot) -> None:
    await bot.add_cog(Work(bot))
