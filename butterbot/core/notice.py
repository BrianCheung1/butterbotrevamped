"""Notice: a one-line result shown at the top of a panel ("✅ Bought 3 tickets").

Carries whether it's good news, so code asks `notice.succeeded` and embeds
take `notice.color`, instead of checking which emoji the text starts with.
"""

from dataclasses import dataclass
from typing import Literal

import discord

from butterbot.core.embeds import Color, Icon

Kind = Literal["success", "failure", "info"]


@dataclass(frozen=True)
class Notice:
    text: str
    kind: Kind = "info"

    @classmethod
    def success(cls, text: str) -> "Notice":
        return cls(f"{Icon.SUCCESS} {text}", "success")

    @classmethod
    def failure(cls, text: str) -> "Notice":
        return cls(f"{Icon.FAILURE} {text}", "failure")

    @classmethod
    def info(cls, text: str) -> "Notice":
        """Text as given: start it with your own emoji."""
        return cls(text, "info")

    @property
    def succeeded(self) -> bool:
        return self.kind == "success"

    @property
    def failed(self) -> bool:
        return self.kind == "failure"

    @property
    def color(self) -> discord.Color:
        return {"success": Color.SUCCESS, "failure": Color.FAILURE}.get(
            self.kind, Color.INFO
        )

    def __str__(self) -> str:
        return self.text
