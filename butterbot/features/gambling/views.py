"""Embeds and buttons for the gambling games."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import discord

from butterbot.core import embeds
from butterbot.core.embeds import BLANK, Color, Icon, error_embed, money, signed
from butterbot.core.logger import setup_logger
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

logger = setup_logger("Gambling")

OUTCOME = {
    True: ("You win!", Color.SUCCESS, Icon.WIN),
    False: ("You lose!", Color.FAILURE, Icon.LOSS),
    None: ("It's a tie!", Color.WARNING, "🤝"),
}


def _round_embed(
    title: str, rnd: Round, user: discord.abc.User | None, detail: str
) -> discord.Embed:
    """Result first, then the board, then the money block."""
    text, color, icon = OUTCOME[rnd.win]
    embed = embeds.make(
        title,
        description=f"## {icon} {text} {signed(rnd.net)}\n{detail}",
        color=color,
        user=user,
    )
    embed.add_field(name="🎟️ Bet", value=f"**{money(rnd.bet)}**", inline=True)
    return embeds.add_balance(embed, wallet=rnd.balance, before=rnd.prev_balance)


def _record(won: int, lost: int, played: int) -> str:
    tied = played - won - lost
    rate = f" • {won / played:.0%} win rate" if played else ""
    return f"Record: {won}W / {lost}L / {tied}T{rate}"


def roll_embed(rnd: RollRound, user: discord.abc.User | None = None) -> discord.Embed:
    detail = f"{Icon.DICE} You rolled **{rnd.player}** • Dealer rolled **{rnd.dealer}**"
    embed = _round_embed(f"{Icon.DICE} Dice Roll", rnd, user, detail)
    lines = []
    for entry in rnd.history:
        emoji = {"win": "✅", "loss": "❌"}.get(entry["result"], "➖")
        when = datetime.fromisoformat(entry["timestamp"]).replace(tzinfo=UTC)
        lines.append(f"{emoji} {money(entry['amount'])} • {embeds.relative(when)}")
    if lines:
        embed.add_field(name="📜 Last 10 rolls", value="\n".join(lines), inline=False)
    s = rnd.stats
    embed.set_footer(text=_record(s["rolls_won"], s["rolls_lost"], s["rolls_played"]))
    return embed


def slots_embed(rnd: SlotsRound, user: discord.abc.User | None = None) -> discord.Embed:
    out = rnd.outcome
    if out.kind == "line":
        detail = f"Three in a line! **×{out.multiplier}**"
    elif out.kind == "fruits":
        detail = f"{out.fruit_count} {out.fruit} fruits! **×{out.multiplier}**"
    else:
        detail = "No matches this time."
    detail = f"{rules.format_board(out.board)}\n{detail}"
    embed = _round_embed(f"{Icon.SLOTS} Slots", rnd, user, detail)
    s = rnd.stats
    embed.set_footer(text=_record(s["slots_won"], s["slots_lost"], s["slots_played"]))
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
                content=None, embed=error_embed(e.message), view=None
            )


# ---------------- Blackjack ----------------


def _hand_field(name: str, hand, extra: str = "") -> tuple[str, str]:
    return f"{name} • {rules.hand_value(hand)}", f"{rules.format_hand(hand)}{extra}"


def blackjack_progress_embed(
    table: BlackjackTable, opening: bool = False, user: discord.abc.User | None = None
) -> discord.Embed:
    game = table.game
    embed = embeds.info(
        f"{Icon.CARDS} Blackjack",
        description=f"🎟️ Bet: **{money(sum(game.bets))}**",
        user=user,
    )
    for i, hand in enumerate(game.hands):
        status = ""
        if not opening:
            if i == game.current and not game.finished[i]:
                status = " ◀ playing"
            elif game.finished[i]:
                status = " ✓"
        name = f"Hand {i + 1}" if len(game.hands) > 1 else "Your hand"
        field, value = _hand_field(
            f"{name}{status}", hand, f"\nBet: {money(game.bets[i])}"
        )
        embed.add_field(name=field, value=value, inline=True)
    embed.add_field(
        name=f"Dealer • {rules.hand_value([game.dealer[0]])}",
        value=f"{rules.EMOJI_MAP.get(game.dealer[0])} ❓",
        inline=False,
    )
    embed.set_footer(text="Hit, stand, double down, split or fold.")
    return embed


def blackjack_result_embed(
    table: BlackjackTable, rnd: Round, user: discord.abc.User | None = None
) -> discord.Embed:
    game = table.game
    detail = "You folded and got half your bet back." if game.folded else ""
    embed = _round_embed(f"{Icon.CARDS} Blackjack", rnd, user, detail)
    if game.folded:
        embed.color = Color.WARNING
    # The money block goes last: move the hands in front of it.
    money_fields = embed.fields[:]
    embed.clear_fields()
    for i, result in enumerate(game.results):
        name = f"Hand {i + 1}" if len(game.results) > 1 else "Your hand"
        field, value = _hand_field(name, result.hand)
        embed.add_field(name=field, value=value, inline=True)
    field, value = _hand_field("Dealer", game.dealer)
    embed.add_field(name=field, value=value, inline=True)
    embed.add_field(name=BLANK, value=BLANK, inline=False)
    for f in money_fields:
        embed.add_field(name=f.name, value=f.value, inline=f.inline)
    s = rnd.stats
    embed.set_footer(
        text=_record(s["blackjacks_won"], s["blackjacks_lost"], s["blackjacks_played"])
    )
    return embed


class BlackjackView(discord.ui.View):
    def __init__(
        self,
        table: BlackjackTable,
        service: GamblingService,
        on_end: Callable[[], None],
        play_again: Callable[[], "PlayAgainView"] | None = None,
    ) -> None:
        super().__init__(timeout=180)
        self.table, self.service, self.on_end = table, service, on_end
        self.play_again = play_again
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
                    text = f"Not enough money: you need {money(game.extra_cost)} more."
                    await interaction.response.send_message(
                        embed=error_embed(text), ephemeral=True
                    )
                    return
            getattr(game, move)()
            if game.done:
                await self._finish(interaction)
            else:
                self.update_buttons()
                await interaction.response.edit_message(
                    embed=blackjack_progress_embed(self.table, user=interaction.user),
                    view=self,
                )

    async def _finish(self, interaction: discord.Interaction) -> None:
        self.stop()
        try:
            rnd = await self.service.settle_blackjack(self.table)
        except BetAlreadySettled:
            return
        finally:
            self.on_end()
        again = self.play_again() if self.play_again else None
        await interaction.response.edit_message(
            embed=blackjack_result_embed(self.table, rnd, interaction.user), view=again
        )
        if again is not None:
            again.message = interaction.message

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
        embed = embeds.failure(
            f"{Icon.TIME} Blackjack timed out",
            description=f"You didn't move in time and lost **{money(lost)}**.",
        )
        try:
            if self.last_interaction:
                await self.last_interaction.edit_original_response(
                    embed=embed, view=None
                )
            elif self.message:
                await self.message.edit(content=None, embed=embed, view=None)
        except discord.HTTPException as e:
            logger.warning(f"Could not show blackjack timeout: {e}")
