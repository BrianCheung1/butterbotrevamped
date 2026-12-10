"""Embeds and buttons for work and the shop. Actions go through WorkService."""

import asyncio
import random
from datetime import UTC, datetime
from time import monotonic, time

import discord

from butterbot.core import embeds
from butterbot.core.embeds import BLANK, Color, Icon, money, signed
from butterbot.features.work import rules
from butterbot.features.work.catalog import SHOP_ITEMS
from butterbot.features.work.rules import WorkType
from butterbot.features.work.service import Purchase, WorkResult, WorkService


def work_embed(user: discord.abc.User, result: WorkResult) -> discord.Embed:
    kind, rec, catch = result.kind, result.record, result.catch
    embed = embeds.success(
        f"{kind.emoji} {kind.title}",
        description=f"You {kind.past_tense} a **{catch.item}**!",
        user=user,
    )
    tool_pct = int(rules.tool_bonus(result.tool) * 100)
    embed.add_field(
        name="💵 Earnings",
        value=(
            f"Catch: {money(catch.value)}\n"
            f"{Icon.LEVEL} Level bonus ({rec.level * 10}%): "
            f"{signed(rec.pay.level_bonus)}\n"
            f"{Icon.TOOL} Tool bonus ({tool_pct}%): {signed(rec.pay.tool_bonus)}\n"
            f"**Total: {money(rec.pay.total)}**"
        ),
        inline=True,
    )
    xp = f"+{catch.xp} XP"
    if result.buff_bonus_xp > 0:
        xp += f" (+{result.buff_bonus_xp} buff)"
    embed.add_field(
        name=f"{Icon.XP} {kind.title} Level {rec.level}",
        value=(
            f"`{embeds.progress_bar(rec.xp, rec.next_level_xp)}`\n"
            f"{rec.xp:,} / {rec.next_level_xp:,} XP\n{xp}"
        ),
        inline=True,
    )
    embed.add_field(name=BLANK, value=BLANK, inline=False)
    embeds.add_balance(embed, wallet=rec.balance, before=result.prev_balance)
    tool = rules.tool_display_name(result.tool) if result.tool else "None (see /shop)"
    embed.add_field(name=f"{Icon.TOOL} Tool", value=tool, inline=True)
    if result.buff_bonus_xp > 0 and result.buff:
        embed.add_field(
            name=f"{Icon.BUFF} XP buff",
            value=f"ends {embeds.relative(result.buff.expires_at)}",
            inline=True,
        )
    return embed


def level_up_embed(user: discord.abc.User, result: WorkResult) -> discord.Embed:
    return embeds.success(
        f"{Icon.LEVEL} Level up!",
        description=(
            f"{user.mention} reached **{result.kind.title} Level "
            f"{result.record.level}**!\nYour level bonus is now "
            f"**{result.record.level * 10}%**."
        ),
    )


def captcha_embed(color: str) -> discord.Embed:
    return embeds.warning(
        "Are you still there?",
        description=f"Press **{color}** to keep working.",
        footer="A wrong answer starts a cooldown.",
    )


def purchase_embed(
    user: discord.abc.User, bought: Purchase, wallet: int
) -> discord.Embed:
    embed = embeds.success(
        f"{Icon.SHOP} Purchase complete",
        description=f"You bought **{bought.name}** for **{money(bought.price)}**.",
        user=user,
    )
    embeds.add_balance(embed, wallet=wallet, before=wallet + bought.price)
    if rules.is_tool(bought.key):
        embed.add_field(
            name="Next step", value="Use `/equip` to start using it.", inline=True
        )
    if bought.expires_at:
        embed.add_field(
            name=f"{Icon.BUFF} Buff active",
            value=f"ends {embeds.relative(bought.expires_at)}",
            inline=True,
        )
    return embed


def equip_embed(key: str) -> discord.Embed:
    return embeds.success(
        "Tool equipped",
        description=(
            f"{Icon.TOOL} **{rules.tool_display_name(key)}** is now your "
            f"{rules.tool_type(key).replace('fishingrod', 'fishing rod')}."
        ),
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

    def ready_at(self, user_id: int) -> datetime:
        return datetime.fromtimestamp(self.cooldown_until.get(user_id, time()), UTC)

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
        self.last_click = 0.0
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
            # Clicks closer together than CLICK_COOLDOWN are ignored, which
            # takes the edge off auto-clickers without bothering real players.
            now = monotonic()
            if now - self.last_click < rules.CLICK_COOLDOWN:
                return
            self.last_click = now
            self.clicks += 1
            if self.clicks >= self.threshold:
                self._show_captcha()
                await interaction.edit_original_response(
                    embed=captcha_embed(self.correct_color), view=self
                )
                return
            result = await self.service.work(self.user_id, self.kind)
            if result.record.leveled_up:
                await interaction.followup.send(
                    embed=level_up_embed(interaction.user, result), ephemeral=True
                )
            await interaction.edit_original_response(
                content=None, embed=work_embed(interaction.user, result), view=self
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
                    embed=embeds.success(
                        "Correct!", description="Press the button to keep working."
                    ),
                    view=self,
                )
                return
            self.sessions.fail_captcha(self.user_id)
            self._close()
            self.stop()
            await interaction.edit_original_response(
                embed=embeds.failure(
                    "Wrong color!",
                    description=f"{Icon.TIME} You can work again "
                    f"{embeds.relative(self.sessions.ready_at(self.user_id))}.",
                ),
                view=self,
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
                content=None,
                embed=embeds.make(
                    f"{self.kind.emoji} {self.kind.title} session ended",
                    description=f"Use `/{self.kind.command}` to start again.",
                    color=Color.NEUTRAL,
                ),
                view=None,
            )
        except discord.HTTPException:
            pass


# ---------------- Shop ----------------


def shop_pages(bank_level: int) -> list[discord.Embed]:
    pages = []

    bank = SHOP_ITEMS["bank_upgrade"]
    embed = embeds.info(
        f"{Icon.SHOP} Shop • {Icon.BANK} Bank upgrade",
        description=f"Your bank is level **{bank_level}**.",
    )
    embed.add_field(
        name=bank["name"],
        value=(
            f"{bank['description']}\n"
            f"{Icon.WALLET} **{money(rules.bank_upgrade_price(bank_level))}**"
        ),
        inline=False,
    )
    pages.append(embed)

    for tool_type, variants in SHOP_ITEMS["tools"].items():
        stat = rules.TOOL_LEVEL_STAT[tool_type]
        label = tool_type.replace("fishingrod", "fishing rod")
        embed = embeds.info(f"{Icon.SHOP} Shop • {Icon.TOOL} {label.capitalize()}s")
        for data in variants.values():
            skill = stat.replace("_level", "").replace("_", " ").capitalize()
            embed.add_field(
                name=data["name"],
                value=(
                    f"{data['description']}\n"
                    f"{Icon.WALLET} **{money(data['price'])}** • "
                    f"{Icon.LEVEL} {skill} level {data.get('level_required', 0)}+"
                ),
                inline=False,
            )
        pages.append(embed)

    for category, buffs in SHOP_ITEMS["buffs"].items():
        embed = embeds.info(
            f"{Icon.SHOP} Shop • {Icon.BUFF} {category.capitalize()} buffs"
        )
        for data in buffs.values():
            embed.add_field(
                name=data["name"],
                value=f"{data['description']}\n{Icon.WALLET} **{money(data['price'])}**",
                inline=False,
            )
        pages.append(embed)

    for number, page in enumerate(pages, start=1):
        page.set_footer(text=f"Page {number}/{len(pages)} • Buy with /shop item:<name>")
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
