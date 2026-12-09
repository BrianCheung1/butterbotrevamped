"""Things that stop an economy action. Each carries the message the user sees."""

from datetime import datetime

from utils.formatting import format_number


class EconomyError(Exception):
    """An action the rules don't allow. `message` is shown to the user."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NoAmount(EconomyError):
    def __init__(self, option: str = "deposit/withdrawal") -> None:
        super().__init__(f"You must specify an amount or choose a {option} option.")


class AmountAndPercent(EconomyError):
    def __init__(self) -> None:
        super().__init__("You can only choose one option: amount or action.")


class NothingAvailable(EconomyError):
    def __init__(self) -> None:
        super().__init__("You have no balance available for this action.")


class InvalidAmount(EconomyError):
    def __init__(self) -> None:
        super().__init__("Invalid amount. Please enter a value greater than 0.")


class InsufficientFunds(EconomyError):
    def __init__(self, available: int) -> None:
        super().__init__(
            "You don't have enough balance for this action. "
            f"Current balance is ${format_number(available)}."
        )
        self.available = available


class BankFull(EconomyError):
    def __init__(self, bank_balance: int, bank_cap: int) -> None:
        super().__init__(
            "You cannot deposit more than your bank capacity.\n"
            f"Current Bank Balance: ${format_number(bank_balance)}.\n"
            f"Current Bank Cap: ${format_number(bank_cap)}"
        )


class AlreadyClaimed(EconomyError):
    def __init__(self, next_reset: datetime) -> None:
        stamp = int(next_reset.timestamp())
        super().__init__(
            "🕒 You've already claimed your daily today! "
            f"Come back <t:{stamp}:R> (at <t:{stamp}:t> your time)."
        )
        self.next_reset = next_reset
