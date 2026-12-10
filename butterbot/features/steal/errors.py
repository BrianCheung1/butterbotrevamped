"""Things that stop a steal. Each carries the message the user sees."""

from datetime import datetime

from butterbot.core.embeds import money
from butterbot.features.economy.errors import EconomyError
from butterbot.features.steal.config import MIN_BALANCE_TO_STEAL


def _when(moment: datetime) -> str:
    stamp = int(moment.timestamp())
    return f"<t:{stamp}:R> (<t:{stamp}:F>)."


class TargetOnCooldown(EconomyError):
    def __init__(self, target_id: int, ready_at: datetime) -> None:
        super().__init__(
            f"<@{target_id}> was stolen from recently. Try again {_when(ready_at)}"
        )


class ThiefOnCooldown(EconomyError):
    def __init__(self, ready_at: datetime) -> None:
        super().__init__(f"You just tried stealing! Try again {_when(ready_at)}")


class TargetTooPoor(EconomyError):
    def __init__(self, target_id: int, balance: int) -> None:
        super().__init__(
            f"<@{target_id}> has only {money(balance)} but needs "
            f"{money(MIN_BALANCE_TO_STEAL)} to steal from!"
        )


class ThiefTooPoor(EconomyError):
    needs_money = True

    def __init__(self) -> None:
        super().__init__(
            f"You need at least {money(MIN_BALANCE_TO_STEAL)} in your wallet to steal."
        )
