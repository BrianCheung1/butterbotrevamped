"""Things that stop an economy action. Each carries the message the user sees."""

from datetime import datetime

from butterbot.core.embeds import money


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


class UnreadableAmount(EconomyError):
    def __init__(self, text: str) -> None:
        shown = text.strip().replace("`", "")[:20] or " "
        super().__init__(
            f"Couldn't read `{shown}` as an amount. "
            "Try `5000`, `5k`, `2.5m`, `50%`, `half` or `all`."
        )


class InsufficientFunds(EconomyError):
    def __init__(self, available: int) -> None:
        super().__init__(
            "You don't have enough balance for this action. "
            f"Current balance is {money(available)}."
        )
        self.available = available


class LastBetTooBig(EconomyError):
    def __init__(self, last: int, available: int) -> None:
        super().__init__(
            f"Your last bet was {money(last)} but your wallet has "
            f"{money(available)}. Choose an amount."
        )


class BankFull(EconomyError):
    def __init__(self, bank_balance: int, bank_cap: int) -> None:
        super().__init__(
            "You cannot deposit more than your bank capacity.\n"
            f"Current Bank Balance: {money(bank_balance)}.\n"
            f"Current Bank Cap: {money(bank_cap)}"
        )


class AlreadyClaimed(EconomyError):
    def __init__(self, next_reset: datetime) -> None:
        stamp = int(next_reset.timestamp())
        super().__init__(
            "🕒 You've already claimed your daily today! "
            f"Come back <t:{stamp}:R> (at <t:{stamp}:t> your time)."
        )
        self.next_reset = next_reset
