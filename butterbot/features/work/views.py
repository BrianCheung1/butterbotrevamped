"""Embeds and buttons for work and the shop. Actions go through WorkService."""

import asyncio
import random
from datetime import UTC, datetime
from time import monotonic, time

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Color, Icon, money, signed
from butterbot.core.views import OwnedView
from butterbot.features.economy import rules as economy_rules
from butterbot.features.economy.titles import PREFIX as TITLE_PREFIX
from butterbot.features.work import rules
from butterbot.features.work.rules import WorkType
from butterbot.features.work.service import Purchase, WorkResult, WorkService


def work_embed(user: discord.abc.User, result: WorkResult) -> discord.Embed:
    """Two parts: what they caught, the pay (a small table when bonuses add
    up to it) and the wallet; then the level and the tool."""
    kind, rec, catch = result.kind, result.record, result.catch
    # The find itself names the first row ("Coal", "Tropical fish"): "Catch"
    # made no sense for mining
    rows = [[embeds.clip(catch.item.capitalize(), 18), money(catch.value)]]
    if rec.pay.level_bonus:
        rows.append(
            [f"Level {level_bonus_pct(rec.level)}%", signed(rec.pay.level_bonus)]
        )
    if rec.pay.tool_bonus:
        tool_pct = int(rules.tool_bonus(result.tool) * 100)
        rows.append([f"Tool {tool_pct}%", signed(rec.pay.tool_bonus)])
    found = f"You {kind.past_tense} a **{catch.item}**"
    if len(rows) > 1:  # bonuses: show the sum
        rows.append(["Total", money(rec.pay.total)])
        found += "!\n" + embeds.table(rows, right={1})
    else:
        found += f" worth **{money(rec.pay.total)}**!"
    embed = embeds.success(
        f"{kind.emoji} {kind.title}", description=found, stamped=False
    )
    embeds.add_balance(embed, wallet=rec.balance, before=result.prev_balance)
    tool = (
        rules.tool_display_name(result.tool)
        if result.tool
        else "none, buy one in /shop"
    )
    embeds.add_part(
        embed,
        embeds.fact(
            f"{Icon.XP} Level {rec.level}",
            f"`{embeds.progress_bar(rec.xp, rec.next_level_xp)}` +{catch.xp} XP",
        ),
        f"-# {rec.xp:,} / {rec.next_level_xp:,} XP to level {rec.level + 1}",
        embeds.fact(f"{Icon.TOOL} Tool", tool),
    )
    if result.daily_ready:
        embeds.add_lines(embed, economy_rules.tip("/daily is ready too"))
    return embed


def level_bonus_pct(level: int) -> int:
    """The pay bonus a work level gives, as a whole percent."""
    return round(level * rules.LEVEL_BONUS * 100)


def level_up_embed(user: discord.abc.User, result: WorkResult) -> discord.Embed:
    return embeds.success(
        f"{Icon.LEVEL} Level up!",
        description=(
            f"{user.mention} reached **{result.kind.title} Level "
            f"{result.record.level}**!\nYour level bonus is now "
            f"**{level_bonus_pct(result.record.level)}%**."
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
        stamped=False,
    )
    embeds.add_balance(embed, wallet=wallet, before=wallet + bought.price)
    if rules.is_tool(bought.key):
        embeds.add_lines(embed, "-# Press **Equip now**, or use `/equip`.")
    elif bought.key.startswith(TITLE_PREFIX):
        embeds.add_lines(
            embed, "-# It's next to your name now. Switch titles in `/equip` → Title."
        )
    return embed


def tool_kind(key: str) -> str:
    """A tool's kind: pickaxe or fishing rod."""
    return rules.tool_type(key).replace("fishingrod", "fishing rod")


def equipped_text(key: str) -> str:
    return f"**{rules.tool_display_name(key)}** is now your {tool_kind(key)}."


def equip_embed(key: str) -> discord.Embed:
    return embeds.success(
        "Tool equipped", description=f"{Icon.TOOL} {equipped_text(key)}"
    )


class WorkSessions:
    """Open work messages, captcha cooldowns, wrong-answer counts and right
    answers in a row, in memory.

    Losing these on a restart is harmless: no money depends on them.
    """

    def __init__(self) -> None:
        self.open: dict[WorkType, dict[int, WorkAgainView]] = {k: {} for k in WorkType}
        self.starting: set[tuple[WorkType, int]] = set()  # opening, no message yet
        self.cooldown_until: dict[int, float] = {}
        self.failures: dict[int, int] = {}
        self.passed: dict[int, int] = {}  # right answers in a row

    def working(self, user_id: int) -> "WorkAgainView | None":
        """The player's open session, mining or fishing (one at a time)."""
        for kind in WorkType:
            if (view := self.open[kind].get(user_id)) is not None:
                return view
        return None

    def starting_kind(self, user_id: int) -> WorkType | None:
        return next((k for k in WorkType if (k, user_id) in self.starting), None)

    def cooldown_left(self, user_id: int) -> int:
        return max(0, int(self.cooldown_until.get(user_id, 0) - time()))

    def fail_captcha(self, user_id: int) -> int:
        """Count a wrong answer and start the cooldown. Returns its length."""
        self.failures[user_id] = self.failures.get(user_id, 0) + 1
        self.passed.pop(user_id, None)
        penalty = rules.captcha_penalty(self.failures[user_id])
        self.cooldown_until[user_id] = time() + penalty
        return penalty

    def ready_at(self, user_id: int) -> datetime:
        return datetime.fromtimestamp(self.cooldown_until.get(user_id, time()), UTC)

    def pass_captcha(self, user_id: int) -> None:
        self.failures.pop(user_id, None)
        self.passed[user_id] = self.passed.get(user_id, 0) + 1

    def skip_captcha(self, user_id: int) -> None:
        """A captcha left unanswered: the next one comes at the usual time."""
        self.passed.pop(user_id, None)

    def threshold(self, user_id: int, rng: random.Random) -> int:
        return rules.captcha_threshold(rng, self.passed.get(user_id, 0))


class WorkAgainView(OwnedView):
    """The Mine Again / Fish Again button, with a colour captcha every 20-30 clicks,
    further apart for each right answer in a row."""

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
        super().__init__(user_id, timeout=rules.SESSION_TIMEOUT)
        self.service = service
        self.sessions = sessions
        self.user_id = user_id
        self.kind = kind
        self.rng = rng or random.Random()
        self.clicks = 0
        self.last_click = 0.0
        self.threshold = sessions.threshold(user_id, self.rng)
        self.correct_color: str | None = None
        self.lock = asyncio.Lock()
        self.message: discord.Message | None = None

        self.work_btn = discord.ui.Button(
            label=kind.again_label, style=discord.ButtonStyle.green
        )
        self.work_btn.callback = self.work_again
        self.add_item(self.work_btn)
        self.color_btns: list[discord.ui.Button] = []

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
                self.sessions.pass_captcha(self.user_id)
                self.threshold = self.sessions.threshold(self.user_id, self.rng)
                await interaction.edit_original_response(
                    embed=embeds.success(
                        "Correct!",
                        description="Press the button to keep working. Each right "
                        "answer in a row makes the next check come later.",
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
        if self.correct_color:
            self.sessions.skip_captcha(self.user_id)
        await self.end(f"Use `/{self.kind.command}` to start again.")

    async def end(self, text: str) -> None:
        """Close the session and say so on its message (timed out, or swapped
        for the other kind of work)."""
        self._close()
        self.stop()
        if self.message is None:
            return
        try:
            await self.message.edit(
                content=None,
                embed=embeds.make(
                    f"{self.kind.emoji} {self.kind.title} session ended",
                    description=text,
                    color=Color.NEUTRAL,
                ),
                view=None,
            )
        except discord.HTTPException:
            pass


def answer_first(kind: WorkType, jump_url: str) -> layout.Still:
    """/mine or /fish while the other session waits on a captcha."""
    return layout.Still(
        layout.card(
            layout.section(
                f"**Answer the check in your {kind.value} session first.**\n"
                "Then you can switch.",
                layout.button("Jump to session", url=jump_url),
            ),
            color=Color.WARNING,
        )
    )


def already_working(kind: WorkType, jump_url: str) -> layout.Still:
    """/mine or /fish while a session is open: a button back to it."""
    return layout.Still(
        layout.card(
            layout.section(
                f"**You're already {kind.value}.**\nYour session is still open.",
                layout.button("Jump to session", url=jump_url),
            ),
            color=Color.WARNING,
        )
    )
