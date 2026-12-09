"""Embeds and buttons for the gambling games. Text matches the old cogs."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import discord

from butterbot.features.economy.errors import EconomyError, InsufficientFunds
from butterbot.features.gambling import rules
from butterbot.features.gambling.repository import BetAlreadySettled
from butterbot.features.gambling.service import (
    BlackjackTable,
    GamblingService,
    RollRound,
    Round,
    SlotsRound,
)
from logger import setup_logger
from utils.formatting import format_number

logger = setup_logger("Gambling")

GREEN, RED, GOLD = discord.Color.green(), discord.Color.red(), discord.Color.gold()


def _money_fields(embed: discord.Embed, rnd: Round) -> None:
    embed.add_field(name="Bet Amount", value=f"${format_number(rnd.bet)}", inline=True)
    embed.add_field(
        name="Previous Balance",
        value=f"${format_number(rnd.prev_balance)}",
        inline=True,
    )
    embed.add_field(
        name="Current Balance", value=f"${format_number(rnd.balance)}", inline=True
    )


def roll_embed(rnd: RollRound) -> discord.Embed:
    text, color = {
        True: ("You win!", GREEN),
        False: ("You lose!", RED),
        None: ("It's a tie!", GOLD),
    }[rnd.win]
    embed = discord.Embed(
        title="🎲 Dice Roll Result",
        description=f"You rolled: **{rnd.player}**\nDealer rolled: **{rnd.dealer}**\n\n**{text}**",
        color=color,
    )
    _money_fields(embed, rnd)
    lines = []
    for entry in rnd.history:
        emoji = {"win": "✅", "loss": "❌"}.get(entry["result"], "➖")
        stamp = int(
            datetime.fromisoformat(entry["timestamp"]).replace(tzinfo=UTC).timestamp()
        )
        lines.append(f"{emoji} Bet: ${format_number(entry['amount'])} — <t:{stamp}:R>")
    if lines:
        embed.add_field(name="Last 10 Rolls", value="\n".join(lines), inline=False)
    s = rnd.stats
    tied = s["rolls_played"] - s["rolls_won"] - s["rolls_lost"]
    embed.set_footer(
        text=f"Rolls Won: {s['rolls_won']} | Lost: {s['rolls_lost']} | Tied: {tied} | Total Played: {s['rolls_played']}"
    )
    return embed


def slots_embed(rnd: SlotsRound) -> discord.Embed:
    out = rnd.outcome
    if out.kind == "line":
        text = f"3 in a line! You win! ${format_number(rnd.bet * out.multiplier)}"
    elif out.kind == "fruits":
        text = f"{out.fruit_count} {out.fruit} fruits! You win! ${format_number(rnd.bet * out.multiplier)}"
    else:
        text = "No Matches"
    embed = discord.Embed(
        title="🎰 Slots", description=text, color=GREEN if out.won else RED
    )
    _money_fields(embed, rnd)
    s = rnd.stats
    embed.set_footer(
        text=f"Slots Won: {s['slots_won']} | Slots Lost: {s['slots_lost']} | Slots Played: {s['slots_played']}"
    )
    return embed


class PlayAgainView(discord.ui.View):
    """'Roll Again' / 'Spin Again' for the player who made the bet."""

    def __init__(
        self,
        user_id: int,
        amount: int | None,
        percent: str | None,
        play: Callable[
            [discord.Interaction, int, int | None, str | None], Awaitable[None]
        ],
        service: GamblingService,
        label: str,
    ) -> None:
        super().__init__(timeout=300)
        self.user_id, self.amount, self.percent = user_id, amount, percent
        self.play, self.service = play, service
        self.message: discord.Message | None = None
        self.play_again.label = label

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Play Again", style=discord.ButtonStyle.green)
    async def play_again(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "You can't use this button.", ephemeral=True
            )
            return
        await interaction.response.defer()
        self.stop()
        try:
            if self.percent:
                bet = await self.service.resolve_bet(
                    self.user_id, None, self.percent, ""
                )
            else:
                bet = await self.service.check_bet(self.user_id, self.amount)
            await self.play(interaction, bet, self.amount, self.percent)
        except EconomyError as e:
            await interaction.edit_original_response(
                content=e.message, embed=None, view=None
            )


# ---------------- Blackjack ----------------


def blackjack_progress_embed(
    table: BlackjackTable, opening: bool = False
) -> discord.Embed:
    game = table.game
    embed = discord.Embed(
        title="Blackjack",
        description=f"Bet Amount: ${format_number(game.original_bet)}"
        if opening
        else None,
        color=discord.Color.blue(),
    )
    for i, hand in enumerate(game.hands):
        status = ""
        if not opening:
            if i == game.current and not game.finished[i]:
                status = " ← Playing"
            elif game.finished[i]:
                status = " ✓"
        name = f"Hand {i + 1}" if len(game.hands) > 1 else "Your hand"
        embed.add_field(
            name=f"{name} ({rules.hand_value(hand)}){status}",
            value=f"{rules.format_hand(hand)}\nBet: ${format_number(game.bets[i])}",
            inline=True,
        )
    embed.add_field(
        name=f"Dealer shows ({rules.hand_value([game.dealer[0]])})",
        value=f"{rules.EMOJI_MAP.get(game.dealer[0])} ❓",
        inline=False,
    )
    return embed


def blackjack_result_embed(table: BlackjackTable, rnd: Round) -> discord.Embed:
    game = table.game
    color = (
        discord.Color.orange()
        if game.folded
        else {True: GREEN, False: RED, None: GOLD}[rnd.win]
    )
    embed = discord.Embed(
        title="Blackjack Results",
        description=f"Original Bet: ${format_number(game.original_bet)}",
        color=color,
    )
    for i, result in enumerate(game.results):
        name = f"Hand {i + 1}" if len(game.results) > 1 else "Your hand"
        embed.add_field(
            name=f"{name} ({rules.hand_value(result.hand)})",
            value=rules.format_hand(result.hand),
            inline=True,
        )
    embed.add_field(
        name=f"Dealer's hand ({rules.hand_value(game.dealer)})",
        value=rules.format_hand(game.dealer),
        inline=False,
    )
    embed.add_field(
        name="Previous Balance",
        value=f"${format_number(rnd.prev_balance)}",
        inline=True,
    )
    embed.add_field(
        name="Current Balance", value=f"${format_number(rnd.balance)}", inline=True
    )
    if rnd.net > 0:
        total = f"Won ${format_number(rnd.net)}"
    elif rnd.net < 0:
        total = f"Lost ${format_number(-rnd.net)}"
    else:
        total = "Push"
    embed.add_field(name="Total Result", value=total, inline=True)
    s = rnd.stats
    ties = s["blackjacks_played"] - s["blackjacks_won"] - s["blackjacks_lost"]
    embed.set_footer(
        text=f"Won: {s['blackjacks_won']} | Lost: {s['blackjacks_lost']} | Tied: {ties} | Played: {s['blackjacks_played']}"
    )
    return embed


class BlackjackView(discord.ui.View):
    def __init__(
        self,
        table: BlackjackTable,
        service: GamblingService,
        on_end: Callable[[], None],
    ) -> None:
        super().__init__(timeout=180)
        self.table, self.service, self.on_end = table, service, on_end
        self.message: discord.Message | None = None
        self.last_interaction: discord.Interaction | None = None
        # Button clicks run concurrently; one move at a time keeps the game consistent.
        self._lock = asyncio.Lock()
        self.update_buttons()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.table.user_id:
            await interaction.response.send_message(
                "This isn't your game!", ephemeral=True
            )
            return False
        self.last_interaction = interaction
        return True

    def update_buttons(self) -> None:
        game = self.table.game
        allowed = {
            "Hit": game.can_hit(),
            "Stand": True,
            "Double Down": game.can_double(),
            "Split": game.can_split(),
            "Fold": game.can_fold(),
        }
        for child in self.children:
            child.disabled = game.done or not allowed[child.label]

    async def _move(
        self, interaction: discord.Interaction, move: str, costs: bool = False
    ) -> None:
        async with self._lock:
            game = self.table.game
            if game.done:
                await interaction.response.defer()
                return
            allowed = {
                "hit": game.can_hit,
                "stand": lambda: True,
                "double": game.can_double,
                "split": game.can_split,
                "fold": game.can_fold,
            }[move]
            if not allowed():
                text = "You cannot hit!" if move == "hit" else "You can't do that now."
                await interaction.response.send_message(text, ephemeral=True)
                return
            if costs:
                try:
                    await self.service.raise_stake(self.table)
                except InsufficientFunds:
                    need = format_number(game.extra_cost)
                    text = (
                        f"Insufficient balance to split. Need: ${need}"
                        if move == "split"
                        else f"Insufficient balance. Need: ${need}"
                    )
                    await interaction.response.send_message(text, ephemeral=True)
                    return
            getattr(game, move)()
            if game.done:
                await self._finish(interaction)
            else:
                self.update_buttons()
                await interaction.response.edit_message(
                    embed=blackjack_progress_embed(self.table), view=self
                )

    async def _finish(self, interaction: discord.Interaction) -> None:
        self.stop()
        try:
            rnd = await self.service.settle_blackjack(self.table)
        except BetAlreadySettled:
            return
        finally:
            self.on_end()
        await interaction.response.edit_message(
            embed=blackjack_result_embed(self.table, rnd), view=None
        )

    @discord.ui.button(label="Hit", style=discord.ButtonStyle.primary, row=0)
    async def hit(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._move(interaction, "hit")

    @discord.ui.button(label="Stand", style=discord.ButtonStyle.secondary, row=0)
    async def stand(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._move(interaction, "stand")

    @discord.ui.button(label="Double Down", style=discord.ButtonStyle.success, row=1)
    async def double_down(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self._move(interaction, "double", costs=True)

    @discord.ui.button(label="Split", style=discord.ButtonStyle.blurple, row=1)
    async def split(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._move(interaction, "split", costs=True)

    @discord.ui.button(label="Fold", style=discord.ButtonStyle.danger, row=2)
    async def fold(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._move(interaction, "fold")

    async def on_timeout(self) -> None:
        async with self._lock:
            if self.table.game.done:
                return
            try:
                lost = await self.service.forfeit_blackjack(self.table)
            except BetAlreadySettled:
                return
            finally:
                self.on_end()
        text = f"⏰ Game timed out. You lost ${format_number(lost)}."
        try:
            if self.last_interaction:
                await self.last_interaction.edit_original_response(
                    content=text, view=None
                )
            elif self.message:
                await self.message.edit(content=text, embed=None, view=None)
        except discord.HTTPException as e:
            logger.warning(f"Could not show blackjack timeout: {e}")
