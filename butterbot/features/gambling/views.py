"""Embeds and buttons for the gambling games."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Color, Icon, money, signed
from butterbot.core.layout import OwnedLayout
from butterbot.core.logger import setup_logger
from butterbot.core.replies import refuse
from butterbot.core.views import OwnedView
from butterbot.features.economy.errors import EconomyError, InsufficientFunds
from butterbot.features.economy.hints import refuse_economy_error
from butterbot.features.economy.views import AmountModal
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


class Replays:
    """'Play again', 'Change bet' and 'How to play' under a game's result, for
    the player who made the bet ('How to play' works for anyone). Shared by
    the embed games (PlayAgainView) and blackjack's V2 result; mixed in
    before the Owned view class."""

    def replays(
        self,
        user_id: int,
        game: str,
        amount: str | None,
        play: Callable[[discord.Interaction, int, str | None], Awaitable[None]],
        service: GamblingService,
        info: Callable[[], discord.Embed] | None,
        bet: int,
    ) -> None:
        # The amount as typed: "50%" is half of the wallet again next time.
        self.user_id, self.game, self.amount = user_id, game, amount
        self.play, self.service, self.bet = play, service, bet
        self.rules = rules_button(info) if info is not None else None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.rules is not None and (
            (interaction.data or {}).get("custom_id") == self.rules.custom_id
        ):
            return True
        return await super().interaction_check(interaction)

    async def replay(self, interaction: discord.Interaction, amount: str | None):
        """Play the same game again with `amount` as typed."""
        if self.is_finished():  # a Change bet form sent after the game moved on
            await refuse(interaction, "That game is over. Use the newest result.")
            return
        await interaction.response.defer()
        self.stop()
        try:
            bet = await self.service.resolve_bet(self.user_id, amount, self.game)
            await self.play(interaction, bet, amount)
        except EconomyError as e:
            await refuse_economy_error(self.service.economy, interaction, e)
            self.grey_out()  # keep the last result, its buttons greyed
            try:
                await interaction.edit_original_response(view=self)
            except discord.HTTPException:
                pass

    async def again(self, interaction: discord.Interaction) -> None:
        await self.replay(interaction, self.amount)

    async def change_bet(self, interaction: discord.Interaction) -> None:
        wallet = await self.service.economy.wallet(self.user_id)
        about = f"In your wallet: {money(wallet)} • Last bet: {money(self.bet)}"
        await interaction.response.send_modal(
            AmountModal("Change your bet", about, self.replay, label="New bet")
        )


class PlayAgainView(Replays, OwnedView):
    """The replay buttons under an embed game's result (roll, slots)."""

    def __init__(
        self,
        user_id: int,
        game: str,
        amount: str | None,
        play: Callable[[discord.Interaction, int, str | None], Awaitable[None]],
        service: GamblingService,
        label: str,
        info: Callable[[], discord.Embed] | None = None,
        *,
        bet: int,
    ) -> None:
        super().__init__(user_id, hint="Start your own game to play.", timeout=300)
        self.replays(user_id, game, amount, play, service, info, bet)
        self.play_again.label = label
        if self.rules is not None:
            self.add_item(self.rules)

    @discord.ui.button(label="Play again", style=discord.ButtonStyle.green)
    async def play_again(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self.again(interaction)

    @discord.ui.button(label="Change bet", emoji="✏️", style=discord.ButtonStyle.primary)
    async def change(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.change_bet(interaction)


# ---------------- Blackjack ----------------


def _hand(name: str, hand, note: str = "") -> str:
    """'**Your hand • 15** ◀ playing' over the cards."""
    return f"**{name} • {rules.hand_value(hand)}**{note}\n{rules.format_hand(hand)}"


def _hand_name(game, i: int) -> str:
    return f"Hand {i + 1}" if len(game.hands) > 1 else "Your hand"


def blackjack_progress_card(
    table: BlackjackTable, opening: bool = False
) -> discord.ui.Container:
    game = table.game
    split = len(game.hands) > 1
    hands = []
    for i, hand in enumerate(game.hands):
        note = ""
        if not opening:
            if i == game.current and not game.finished[i]:
                note = " ◀ playing"
            elif game.finished[i]:
                note = " ✓"
        # Each hand's own bet only matters once there are several.
        bet = f"\n-# Bet {money(game.bets[i])}" if split else ""
        hands.append(_hand(_hand_name(game, i), hand, note) + bet)
    up = game.dealer[0]
    shows = "A" if up == "A" else rules.hand_value([up])
    return layout.card(
        layout.heading(f"{Icon.CARDS} Blackjack"),
        layout.text(f"🎟️ {'Total bet' if split else 'Bet'} **{money(sum(game.bets))}**"),
        layout.divider(),
        layout.text("\n".join(hands)),
        layout.text(f"**Dealer shows {shows}**\n{rules.EMOJI_MAP.get(up)} ❓"),
        layout.small(
            "Dealer checked for blackjack • stands on hard 17, hits soft 17 • "
            f"Fold returns {money(game.bets[0] - game.fold_cost)}"
        ),
    )


def blackjack_result_card(
    table: BlackjackTable, rnd: Round, timed_out: bool = False
) -> discord.ui.Container:
    """The outcome first, then every hand and the dealer's, then the money."""
    game = table.game
    if game.folded:
        detail = f"You folded and got back **{money(rnd.bet + rnd.net)}**."
    elif game.dealer_blackjack and not game.first_move_done[0]:
        detail = "The dealer had blackjack."
    elif len(game.hands) > 1:
        detail = f"Split into {len(game.hands)} hands."
    else:
        detail = ""
    lines = [
        f"{Icon.TIME} Out of time: your hands stood." if timed_out else "",
        detail,
        progress_lines(rnd.progress),
    ]
    text, color, icon = OUTCOME[rnd.win]
    head = f"## {icon} {text} {signed(rnd.net)}"
    if body := "\n".join(x for x in lines if x):
        head += f"\n{body}"
    hands = [_hand(_hand_name(game, i), r.hand) for i, r in enumerate(game.results)]
    s = rnd.stats
    return layout.card(
        layout.small(f"{Icon.CARDS} Blackjack"),
        layout.text(head),
        layout.divider(),
        layout.text("\n".join([*hands, _hand("Dealer", game.dealer)])),
        layout.divider(),
        layout.text(
            f"🎟️ Bet **{money(rnd.bet)}** • {Icon.WALLET} Wallet "
            + embeds.wallet_line(rnd.balance, rnd.prev_balance)
        ),
        layout.small(
            _record(s["blackjacks_won"], s["blackjacks_lost"], s["blackjacks_played"])
        ),
        color=Color.WARNING if game.folded else color,
    )


class BlackjackResult(Replays, OwnedLayout):
    """A finished blackjack game, with Play again, Change bet and How to play
    under it."""

    def __init__(
        self,
        table: BlackjackTable,
        rnd: Round,
        amount: str | None,
        play: Callable[[discord.Interaction, int, str | None], Awaitable[None]],
        service: GamblingService,
        *,
        bet: int,
        timed_out: bool = False,
    ) -> None:
        super().__init__(table.user_id, hint="Run `/blackjack` to play.", timeout=300)
        self.replays(
            table.user_id, "blackjack", amount, play, service,
            blackjack_rules_embed, bet,
        )  # fmt: skip
        self.card = blackjack_result_card(table, rnd, timed_out)

    def draw(self) -> None:
        self.add_item(self.card)
        buttons = [
            layout.button("Play again", self.again, style=discord.ButtonStyle.green),
            layout.button(
                "Change bet",
                self.change_bet,
                emoji="✏️",
                style=discord.ButtonStyle.primary,
            ),  # fmt: skip
        ]
        self.add_item(layout.row(*buttons, self.rules))


# Each move's button: (label, move, its colour while it can be pressed, costs).
MOVES = (
    ("Hit", "hit", discord.ButtonStyle.primary, False),
    ("Stand", "stand", discord.ButtonStyle.secondary, False),
    ("Double down", "double", discord.ButtonStyle.success, True),
    ("Split", "split", discord.ButtonStyle.primary, True),
    ("Fold", "fold", discord.ButtonStyle.danger, False),
)


class BlackjackView(OwnedLayout):
    """A blackjack game being played: the table, a button per move (a move
    that can't be made now is grey and greyed out) and How to play."""

    def __init__(
        self,
        table: BlackjackTable,
        service: GamblingService,
        on_end: Callable[[], None],
        result: Callable[[Round, bool], BlackjackResult],
    ) -> None:
        super().__init__(table.user_id, hint="Run `/blackjack` to play.", timeout=180)
        self.table, self.service, self.on_end = table, service, on_end
        self.result = result  # the finished screen, given the round and timed_out
        self.opening = True
        self.rules = rules_button(blackjack_rules_embed)
        # Button clicks run concurrently; one move at a time keeps the game consistent.
        self._lock = asyncio.Lock()

    def _allowed(self, move: str) -> bool:
        game = self.table.game
        return (
            not game.done
            and {
                "hit": game.can_hit,
                "stand": lambda: True,
                "double": game.can_double,
                "split": game.can_split,
                "fold": game.can_fold,
            }[move]()
        )

    def _button(self, label, move, style, costs) -> discord.ui.Button:
        async def pressed(interaction: discord.Interaction) -> None:
            await self._move(interaction, move, costs)

        allowed = self._allowed(move)
        return layout.button(
            label,
            pressed if allowed else None,
            style=style if allowed else discord.ButtonStyle.secondary,
        )

    def draw(self) -> None:
        self.add_item(blackjack_progress_card(self.table, self.opening))
        hit, stand, double, split, fold = (self._button(*m) for m in MOVES)
        self.add_item(layout.row(hit, stand, double))
        self.add_item(layout.row(split, fold, self.rules))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if (interaction.data or {}).get("custom_id") == self.rules.custom_id:
            return True  # How to play works for anyone
        return await super().interaction_check(interaction)

    async def _move(
        self, interaction: discord.Interaction, move: str, costs: bool = False
    ) -> None:
        async with self._lock:
            game = self.table.game
            if game.done:
                await interaction.response.defer()
                return
            if not self._allowed(move):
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
            self.opening = False
            if game.done:
                await self._finish(interaction)
            else:
                await self.show(interaction)

    async def _finish(self, interaction: discord.Interaction) -> None:
        self.stop()
        try:
            rnd = await self.service.settle_blackjack(self.table)
        except BetAlreadySettled:
            self.redraw()
            self.grey_out()  # the game was settled elsewhere: nothing to press
            await interaction.response.edit_message(view=self)
            return
        finally:
            self.on_end()
        result = self.result(rnd, False)
        result.message = self.message
        await result.show(interaction)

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
        result = self.result(rnd, True)
        result.redraw()
        result.message, result.origin = self.message, self.origin
        try:
            if self.origin is not None:  # the newest click's token lasts longest
                await self.origin.edit_original_response(view=result)
            elif self.message is not None:
                await self.message.edit(view=result)
        except discord.HTTPException as e:
            logger.warning(f"Could not show blackjack timeout: {e}")
