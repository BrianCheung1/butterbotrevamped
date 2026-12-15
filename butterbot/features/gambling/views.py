"""Embeds and buttons for the gambling games."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import discord

from butterbot.core import embeds
from butterbot.core.embeds import BLANK, Color, Icon, money, signed
from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.core.views import OwnedView
from butterbot.features.economy.errors import EconomyError, InsufficientFunds
from butterbot.features.economy.hints import refuse_economy_error
from butterbot.features.gambling import rules
from butterbot.features.gambling.repository import BetAlreadySettled
from butterbot.features.gambling.rules import Progress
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


RECORD_CALLOUTS = {
    "biggest_win": "🏆 **New biggest win!**",
    "biggest_loss": "💀 **New biggest loss.**",
    "best_win_streak": "🔥 **New longest win streak!**",
}


def streak_text(streak: int) -> str:
    if streak >= 2:
        return f"🔥 {streak} wins in a row"
    if streak <= -2:
        return f"🧊 {-streak} losses in a row"
    return ""


def progress_lines(p: Progress) -> str:
    """The streak and session line, then any records broken."""
    parts = [streak_text(p.streak)]
    if p.session_games >= 2:
        parts.append(f"Session: {signed(p.session_net)} over {p.session_games} games")
    lines = [" • ".join(x for x in parts if x)]
    lines += [RECORD_CALLOUTS[r] for r in p.new_records]
    return "\n".join(x for x in lines if x)


def _round_embed(
    title: str, rnd: Round, user: discord.abc.User | None, detail: str
) -> discord.Embed:
    """Result first, then the board, then the money block."""
    text, color, icon = OUTCOME[rnd.win]
    extra = progress_lines(rnd.progress)
    if extra:
        detail = f"{detail}\n{extra}" if detail else extra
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


# Odds of each prize, from tests/gambling/test_slots_odds.py's exact count.
SLOTS_ODDS = {
    "line": "1 in 11",
    3: "1 in 5", 4: "1 in 21", 5: "1 in 148", 6: "1 in 1,553",
    7: "1 in 25,362", 8: "1 in 710,147", 9: "1 in 44.7 million",
}  # fmt: skip


def slots_rules_embed() -> discord.Embed:
    fruits = " ".join(rules.SPECIAL_EMOJIS)
    lines = [
        f"**Three in a line** (row, column or diagonal) • ×{rules.LINE_MULTIPLIER} "
        f"• {SLOTS_ODDS['line']}"
    ]
    lines += [
        f"**{count} of one special fruit** anywhere • ×{mult:,} • {SLOTS_ODDS[count]}"
        for count, mult in rules.FRUIT_REWARDS.items()
    ]
    return embeds.info(
        f"{Icon.SLOTS} How to play: Slots",
        description=(
            "Each spin fills a 3×3 board with fruit. You win with three of a "
            "kind in a line, or enough special fruits anywhere on the board.\n\n"
            f"**Paytable** • special fruits: {fruits}\n" + "\n".join(lines) + "\n\n"
            "A spin pays the better of its line and its fruit count. "
            "Winnings are on top of your bet coming back.\n"
            "-# You win about 1 spin in 3; slots returns about 96% of bets over time."
        ),
    )


def rules_button(
    info: Callable[[], discord.Embed], label: str = "How to play", emoji: str = "❔"
) -> discord.ui.Button:
    """A button that shows a game's rules privately to whoever presses it."""
    button = discord.ui.Button(
        label=label, emoji=emoji, style=discord.ButtonStyle.secondary
    )

    async def show(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(embed=info(), ephemeral=True)

    button.callback = show
    return button


def roll_rules_embed() -> discord.Embed:
    return embeds.info(
        f"{Icon.DICE} How to play: Roll",
        description=(
            f"You and the dealer each roll **{rules.ROLL_MIN}–{rules.ROLL_MAX}**.\n"
            "• **Higher roll wins:** you get your bet back plus the same again.\n"
            "• **Lower roll loses** your bet.\n"
            "• **Same roll:** a tie, and your bet comes back.\n\n"
            "-# Leave the amount empty to bet the same as last time."
        ),
    )


def blackjack_rules_embed() -> discord.Embed:
    return embeds.info(
        f"{Icon.CARDS} How to play: Blackjack",
        description=(
            "Get closer to **21** than the dealer without going over.\n"
            "-# 2–10 count as shown, J/Q/K count 10, and an Ace counts 1 or 11.\n\n"
            "**Blackjack** (an Ace and a 10-card as your first two cards) pays "
            "**3:2**. A 21 after splitting pays 1:1.\n"
            "**The dealer** draws until 17, hits a soft 17 (Ace + 6), and checks "
            "for blackjack before you play.\n"
            "**A tie** gives your bet back.\n\n"
            "**Hit:** take a card. **Stand:** keep your hand.\n"
            "**Double down:** double your bet for exactly one more card.\n"
            "**Split:** turn a pair into two hands, each with its own bet "
            "(up to 4 hands; split Aces get one card each).\n"
            "**Fold:** give up before your first move and get half your bet back.\n\n"
            "-# If you don't move for 3 minutes, your hands stand."
        ),
    )


class BetModal(discord.ui.Modal, title="Change your bet"):
    """Play again with a different amount, typed like the command's."""

    def __init__(self, again: "PlayAgainView", wallet: int, last: str) -> None:
        super().__init__()
        self.again = again
        self.amount = discord.ui.TextInput(
            placeholder="5000, 5k, 50% or all", max_length=20
        )
        self.add_item(
            discord.ui.Label(
                text="New bet",
                description=f"In your wallet: {money(wallet)} • Last bet: {last}",
                component=self.amount,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.again.replay(interaction, self.amount.value.strip())


class PlayAgainView(OwnedView):
    """'Roll again' / 'Spin again' / 'Play again', and 'Change bet', for the
    player who made the bet."""

    def __init__(
        self,
        user_id: int,
        game: str,
        amount: str | None,
        play: Callable[[discord.Interaction, int, str | None], Awaitable[None]],
        service: GamblingService,
        label: str,
        info: Callable[[], discord.Embed] | None = None,
        bet: int | None = None,
    ) -> None:
        super().__init__(None, timeout=300)
        # The amount as typed: "50%" is half of the wallet again next time.
        self.user_id, self.game, self.amount = user_id, game, amount
        self.play, self.service, self.bet = play, service, bet
        self.message: discord.Message | None = None
        self.play_again.label = label
        if info is not None:
            self.add_item(rules_button(info))

    async def _is_mine(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await refuse(interaction, "This isn't your game. Start your own to play.")
            return False
        return True

    async def replay(self, interaction: discord.Interaction, amount: str | None):
        """Play the same game again with `amount` as typed."""
        await interaction.response.defer()
        self.stop()
        try:
            bet = await self.service.resolve_bet(self.user_id, amount, self.game)
            await self.play(interaction, bet, amount)
        except EconomyError as e:
            await refuse_economy_error(self.service.economy, interaction, e)
            try:  # keep the last result, without a button that no longer works
                await interaction.edit_original_response(view=None)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Play again", style=discord.ButtonStyle.green)
    async def play_again(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if await self._is_mine(interaction):
            await self.replay(interaction, self.amount)

    @discord.ui.button(label="Change bet", emoji="✏️", style=discord.ButtonStyle.primary)
    async def change_bet(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not await self._is_mine(interaction):
            return
        wallet = await self.service.economy.wallet(self.user_id)
        last = money(self.bet) if self.bet is not None else (self.amount or "–")
        await interaction.response.send_modal(BetModal(self, wallet, last))


# ---------------- Blackjack ----------------


def _hand_field(name: str, hand, extra: str = "") -> tuple[str, str]:
    return f"{name} • {rules.hand_value(hand)}", f"{rules.format_hand(hand)}{extra}"


def blackjack_progress_embed(
    table: BlackjackTable, opening: bool = False, user: discord.abc.User | None = None
) -> discord.Embed:
    game = table.game
    embed = embeds.info(
        f"{Icon.CARDS} Blackjack",
        description=(
            f"🎟️ {'Total bet' if len(game.hands) > 1 else 'Bet'}: "
            f"**{money(sum(game.bets))}**"
        ),
        user=user,
    )
    split = len(game.hands) > 1
    for i, hand in enumerate(game.hands):
        status = ""
        if not opening:
            if i == game.current and not game.finished[i]:
                status = " ◀ playing"
            elif game.finished[i]:
                status = " ✓"
        name = f"Hand {i + 1}" if len(game.hands) > 1 else "Your hand"
        # Each hand's own bet only matters once there are several.
        extra = f"\nBet: {money(game.bets[i])}" if split else ""
        field, value = _hand_field(f"{name}{status}", hand, extra)
        embed.add_field(name=field, value=value, inline=True)
    up = game.dealer[0]
    shows = "A" if up == "A" else rules.hand_value([up])
    embed.add_field(
        name=f"Dealer shows {shows}",
        value=f"{rules.EMOJI_MAP.get(up)} ❓",
        inline=False,
    )
    embed.set_footer(
        text="Dealer checked for blackjack • stands on hard 17, hits soft 17 • "
        f"Fold returns {money(game.bets[0] - game.fold_cost)}"
    )
    return embed


def blackjack_result_embed(
    table: BlackjackTable,
    rnd: Round,
    user: discord.abc.User | None = None,
    timed_out: bool = False,
) -> discord.Embed:
    game = table.game
    if game.folded:
        detail = f"You folded and got back **{money(rnd.bet + rnd.net)}**."
    elif game.dealer_blackjack and not game.first_move_done[0]:
        detail = "The dealer had blackjack."
    elif len(game.hands) > 1:
        detail = f"Split into {len(game.hands)} hands."
    else:
        detail = ""
    if timed_out:
        detail = f"{Icon.TIME} Out of time: your hands stood.\n{detail}"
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


class BlackjackView(OwnedView):
    def __init__(
        self,
        table: BlackjackTable,
        service: GamblingService,
        on_end: Callable[[], None],
        play_again: Callable[[], "PlayAgainView"] | None = None,
    ) -> None:
        super().__init__(table.user_id, hint="Run `/blackjack` to play.", timeout=180)
        self.table, self.service, self.on_end = table, service, on_end
        self.play_again = play_again
        self.message: discord.Message | None = None
        self.last_interaction: discord.Interaction | None = None
        # Button clicks run concurrently; one move at a time keeps the game consistent.
        self._lock = asyncio.Lock()
        rules_btn = rules_button(blackjack_rules_embed)
        rules_btn.row = 1
        self.add_item(rules_btn)
        self.update_buttons()

    def update_buttons(self) -> None:
        game = self.table.game
        allowed = {
            "Hit": game.can_hit(),
            "Stand": True,
            "Double down": game.can_double(),
            "Split": game.can_split(),
            "Fold": game.can_fold(),
        }
        for child in self.children:
            child.disabled = game.done or not allowed.get(child.label, True)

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
                await refuse(interaction, text)
                return
            if costs:
                try:
                    await self.service.raise_stake(self.table)
                except InsufficientFunds:
                    text = f"Not enough money: you need {money(game.extra_cost)} more."
                    await refuse(interaction, text)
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
            await interaction.response.edit_message(view=None)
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

    @discord.ui.button(label="Double down", style=discord.ButtonStyle.success, row=1)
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
            # Out of time: every hand stands and the game is settled normally.
            self.table.game.stand_all()
            try:
                rnd = await self.service.settle_blackjack(self.table)
            except BetAlreadySettled:
                return
            finally:
                self.on_end()
        user = self.last_interaction.user if self.last_interaction else None
        embed = blackjack_result_embed(self.table, rnd, user, timed_out=True)
        try:
            if self.last_interaction:
                await self.last_interaction.edit_original_response(
                    embed=embed, view=None
                )
            elif self.message:
                await self.message.edit(content=None, embed=embed, view=None)
        except discord.HTTPException as e:
            logger.warning(f"Could not show blackjack timeout: {e}")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        self.last_interaction = interaction
        return True
