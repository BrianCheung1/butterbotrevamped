"""Embeds and buttons for work and the shop. Actions go through WorkService."""

import asyncio
import random
from datetime import UTC, datetime
from time import time

import discord

from butterbot.features.work import rules
from butterbot.features.work.rules import WorkType
from butterbot.features.work.service import WorkResult, WorkService
from constants.shop_config import SHOP_ITEMS
from utils.formatting import format_number

BLANK = "​"


def work_embed(user: discord.abc.User, result: WorkResult) -> discord.Embed:
    kind, rec = result.kind, result.record
    tool_display = (
        rules.tool_display_name(result.tool) if result.tool else "No tool equipped"
    )
    tool_pct = int(rules.tool_bonus(result.tool) * 100)

    embed = discord.Embed(
        title=f"{kind.emoji} {user.display_name}'s {kind.title} Results",
        description=(
            f"You {kind.past_tense} a **{result.catch.item}** worth "
            f"**${format_number(result.catch.value)}**!"
        ),
        color=discord.Color.green(),
        timestamp=datetime.now(UTC),
    )
    embed.add_field(
        name="💰 Prev Balance", value=f"${result.prev_balance:,}", inline=True
    )
    embed.add_field(name="💰 New Balance", value=f"${rec.balance:,}", inline=True)
    embed.add_field(name="💰 Total Earned", value=f"${rec.pay.total:,}", inline=True)

    xp_line = f"LVL: {rec.level} | XP: {rec.xp}/{rec.next_level_xp}"
    if result.buff_bonus_xp > 0:
        xp_line += f"\n📊 Gained: {result.catch.xp} + {result.buff_bonus_xp} (buff)"
    embed.add_field(name="🔹 XP Progress", value=xp_line, inline=True)
    embed.add_field(
        name="📈 Level Bonus",
        value=(
            f"${format_number(rec.pay.level_bonus)} "
            f"({rec.level * 10}% from level {rec.level})"
        ),
        inline=True,
    )
    if result.buff_bonus_xp > 0 and result.buff:
        expiry = f"<t:{int(result.buff.expires_at.timestamp())}:R>"
        embed.add_field(name="⏳ XP Buff Status", value=expiry, inline=True)
    else:
        embed.add_field(name=BLANK, value=BLANK, inline=True)

    embed.add_field(name="🛠️ Tool Used", value=tool_display, inline=True)
    embed.add_field(
        name="🔧 Tool Bonus",
        value=f"${format_number(rec.pay.tool_bonus)} ({tool_pct}%)",
        inline=True,
    )
    embed.add_field(name=BLANK, value=BLANK, inline=True)
    return embed


def level_up_message(user: discord.abc.User, result: WorkResult) -> str:
    return (
        f"🎉 {user.mention} leveled up to "
        f"**{result.kind.title} Level {result.record.level}**!"
    )


class WorkSessions:
    """Open work messages, captcha cooldowns and wrong-answer counts, in memory.

    Losing these on a restart is harmless: no money depends on them.
    """

    def __init__(self) -> None:
        self.open: dict[WorkType, dict[int, discord.Message]] = {
            k: {} for k in WorkType
        }
        self.cooldown_until: dict[int, float] = {}
        self.failures: dict[int, int] = {}

    def cooldown_left(self, user_id: int) -> int:
        return max(0, int(self.cooldown_until.get(user_id, 0) - time()))

    def fail_captcha(self, user_id: int) -> int:
        """Count a wrong answer and start the cooldown. Returns its length."""
        self.failures[user_id] = self.failures.get(user_id, 0) + 1
        penalty = rules.captcha_penalty(self.failures[user_id])
        self.cooldown_until[user_id] = time() + penalty
        return penalty

    def pass_captcha(self, user_id: int) -> None:
        self.failures.pop(user_id, None)


class WorkAgainView(discord.ui.View):
    """The Mine Again / Fish Again button, with a colour captcha every 20-30 clicks."""

    COLORS = [
        ("Green", discord.ButtonStyle.green),
        ("Red", discord.ButtonStyle.red),
        ("Blue", discord.ButtonStyle.blurple),
    ]

    def __init__(
        self,
        service: WorkService,
        sessions: WorkSessions,
        user_id: int,
        kind: WorkType,
        rng: random.Random | None = None,
    ) -> None:
        super().__init__(timeout=rules.SESSION_TIMEOUT)
        self.service = service
        self.sessions = sessions
        self.user_id = user_id
        self.kind = kind
        self.rng = rng or random.Random()
        self.clicks = 0
        self.threshold = rules.captcha_threshold(self.rng)
        self.correct_color: str | None = None
        self.lock = asyncio.Lock()
        self.message: discord.Message | None = None

        self.work_btn = discord.ui.Button(
            label=kind.again_label, style=discord.ButtonStyle.green
        )
        self.work_btn.callback = self.work_again
        self.add_item(self.work_btn)
        self.color_btns: list[discord.ui.Button] = []

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "You cannot use this button.", ephemeral=True
            )
            return False
        return True

    async def work_again(self, interaction: discord.Interaction) -> None:
        async with self.lock:
            await interaction.response.defer()
            if self.correct_color:
                return
            self.clicks += 1
            if self.clicks >= self.threshold:
                self._show_captcha()
                await interaction.edit_original_response(
                    content=f"Pick **{self.correct_color}** to continue!", view=self
                )
                return
            result = await self.service.work(self.user_id, self.kind)
            if result.record.leveled_up:
                await interaction.followup.send(
                    level_up_message(interaction.user, result), ephemeral=True
                )
            await interaction.edit_original_response(
                embed=work_embed(interaction.user, result), view=self
            )

    def _show_captcha(self) -> None:
        self.correct_color = self.rng.choice([c for c, _ in self.COLORS])
        self.work_btn.disabled = True
        for color, style in self.COLORS:
            button = discord.ui.Button(label=color, style=style)

            async def pick(interaction: discord.Interaction, c: str = color) -> None:
                await self.answer(interaction, c)

            button.callback = pick
            self.color_btns.append(button)
            self.add_item(button)

    async def answer(self, interaction: discord.Interaction, color: str) -> None:
        async with self.lock:
            await interaction.response.defer()
            if self.correct_color is None:
                return
            if color == self.correct_color:
                for button in self.color_btns:
                    self.remove_item(button)
                self.color_btns.clear()
                self.correct_color = None
                self.work_btn.disabled = False
                self.clicks = 0
                self.threshold = rules.captcha_threshold(self.rng)
                self.sessions.pass_captcha(self.user_id)
                await interaction.edit_original_response(
                    content="✅ Correct! You can continue.", view=self
                )
                return
            self.sessions.fail_captcha(self.user_id)
            self._close()
            self.stop()
            await interaction.edit_original_response(
                content="❌ Wrong color! Cooldown started.", view=self
            )

    def _close(self) -> None:
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        self.sessions.open[self.kind].pop(self.user_id, None)

    async def on_timeout(self) -> None:
        self._close()
        if self.message is None:
            return
        try:
            await self.message.edit(
                content=f"{self.kind.title} session timed out.", embed=None, view=None
            )
        except discord.HTTPException:
            pass


# ---------------- Shop ----------------


def shop_pages(bank_level: int) -> list[discord.Embed]:
    pages = []

    bank = SHOP_ITEMS["bank_upgrade"]
    embed = discord.Embed(title="🏦 Bank Upgrade", color=discord.Color.gold())
    embed.add_field(
        name=bank["name"],
        value=(
            f"{bank['description']}\n"
            f"Cost: ${format_number(rules.bank_upgrade_price(bank_level))}"
        ),
        inline=False,
    )
    pages.append(embed)

    for tool_type, variants in SHOP_ITEMS["tools"].items():
        stat = rules.TOOL_LEVEL_STAT[tool_type]
        label = tool_type.replace("fishingrod", "fishing rod")
        embed = discord.Embed(
            title=f"🛠️ {label.capitalize()}s", color=discord.Color.green()
        )
        for data in variants.values():
            requirement = (
                f"Requires {stat.replace('_', ' ').capitalize()} Level "
                f"{data.get('level_required', 0)}"
            )
            embed.add_field(
                name=data["name"],
                value=(
                    f"{data['description']}\n"
                    f"Cost: ${format_number(data['price'])}\n{requirement}"
                ),
                inline=False,
            )
        pages.append(embed)

    for category, buffs in SHOP_ITEMS["buffs"].items():
        embed = discord.Embed(
            title=f"{category.capitalize()} Buffs", color=discord.Color.purple()
        )
        for data in buffs.values():
            embed.add_field(
                name=data["name"],
                value=f"{data['description']}\nCost: ${format_number(data['price'])}",
                inline=False,
            )
        pages.append(embed)
    return pages


class ShopView(discord.ui.View):
    def __init__(self, user_id: int, pages: list[discord.Embed]) -> None:
        super().__init__(timeout=180)
        self.user_id = user_id
        self.pages = pages
        self.page = 0

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    @discord.ui.button(
        label="Previous", style=discord.ButtonStyle.secondary, disabled=True
    )
    async def previous_button(self, interaction, button) -> None:
        self.page -= 1
        await self._show(interaction)

    @discord.ui.button(label="Next", style=discord.ButtonStyle.secondary)
    async def next_button(self, interaction, button) -> None:
        self.page += 1
        await self._show(interaction)

    async def _show(self, interaction: discord.Interaction) -> None:
        self.previous_button.disabled = self.page == 0
        self.next_button.disabled = self.page == len(self.pages) - 1
        await interaction.response.edit_message(embed=self.pages[self.page], view=self)
