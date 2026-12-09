"""Things that stop a steal. Each carries the message the user sees."""

from datetime import datetime

from butterbot.features.economy.errors import EconomyError
from constants.steal_config import MIN_BALANCE_TO_STEAL
from utils.formatting import format_number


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
            f"<@{target_id}> has only ${format_number(balance)} but needs "
            f"${format_number(MIN_BALANCE_TO_STEAL)} to steal from!"
        )


class ThiefTooPoor(EconomyError):
    def __init__(self) -> None:
        super().__init__(f"You need ${format_number(MIN_BALANCE_TO_STEAL)} to steal!")
