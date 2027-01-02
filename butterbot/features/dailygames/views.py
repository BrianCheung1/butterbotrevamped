"""The card posted in the channel when someone finishes a daily game
(decision 0020), with a Play button that opens the Activity."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Color, Icon
from butterbot.features.dailygames import rules

PLAY_ID = "dailygames:play"  # fixed: old result cards' Play buttons still work

Click = Callable[[discord.Interaction], Awaitable[None]]


@dataclass(frozen=True)
class Finished:
    user_id: int
    chips: int
    place: int | None  # on today's board in the channel's server
    streak: int  # days in a row played
    late: bool = False  # yesterday's run, finished just after midnight


def result_text(done: Finished) -> str:
    change = done.chips - rules.START_CHIPS
    day = "yesterday" if done.late else "today"
    lines = [
        f"**{Icon.CARDS} <@{done.user_id}> finished {day}'s blackjack run**",
        f"**{done.chips:,} chips** ({change:+,}) after "
        f"{embeds.plural(rules.HANDS, 'hand')}",
    ]
    facts = []
    if done.place is not None:
        facts.append(f"#{done.place} {day}")
    if done.streak > 1:
        facts.append(f"{Icon.STREAK} {done.streak} days in a row")
    if facts:
        lines.append(" · ".join(facts))
    return "\n".join(lines)


class ResultCard(layout.LastingLayout):
    """A finished run, posted where the Activity was opened. Lasting: anyone
    can press Play on it any day, so the button has a fixed custom_id (the
    cog registers a copy with no result for old cards' clicks)."""

    def __init__(self, play: Click, done: Finished | None = None) -> None:
        super().__init__()
        self.play, self.done = play, done
        self.redraw()

    def draw(self) -> None:
        button = layout.button(
            "Play today's run",
            self.play,
            emoji=Icon.CARDS,
            style=discord.ButtonStyle.primary,
            custom_id=PLAY_ID,
        )
        if self.done is None:
            self.add_item(layout.row(button))
            return
        self.add_item(
            layout.card(
                layout.text(result_text(self.done)),
                layout.small(
                    f"Everyone gets the same cards each day: "
                    f"{rules.START_CHIPS:,} chips, {rules.HANDS} hands, "
                    "most chips wins."
                ),
                layout.row(button),
                color=Color.SUCCESS
                if self.done.chips >= rules.START_CHIPS
                else Color.FAILURE,
            )
        )
