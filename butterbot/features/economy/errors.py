"""Things that stop an economy action. Each carries the message the user sees."""

from datetime import datetime

from butterbot.core.embeds import money


class EconomyError(Exception):
    """An action the rules don't allow. `message` is shown to the user.

    `needs_money` errors get a hint on where to find money (see hints.py).
    """

    needs_money = False

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NothingAvailable(EconomyError):
    needs_money = True

    def __init__(self) -> None:
        super().__init__("You don't have any money for that.")


class InvalidAmount(EconomyError):
    def __init__(self) -> None:
        super().__init__("The amount must be more than 0.")


class UnreadableAmount(EconomyError):
    def __init__(self, text: str) -> None:
        shown = text.strip().replace("`", "")[:20] or " "
        super().__init__(
            f"Couldn't read `{shown}` as an amount. "
            "Try `5000`, `5k`, `2.5m`, `50%`, `half` or `all`."
        )


class InsufficientFunds(EconomyError):
    needs_money = True

    def __init__(self, available: int) -> None:
        super().__init__(
            f"You don't have enough money for that: you have {money(available)}."
        )
        self.available = available


class LastBetTooBig(EconomyError):
    needs_money = True

    def __init__(self, last: int, available: int) -> None:
        super().__init__(
            f"Your last bet was {money(last)} but your wallet has "
            f"{money(available)}. Choose an amount."
        )


class BankFull(EconomyError):
    def __init__(self, bank_balance: int, bank_cap: int) -> None:
        super().__init__(
            f"Your bank is full at {money(bank_cap)}. Upgrade it in /shop to keep more."
        )


class AlreadyClaimed(EconomyError):
    def __init__(self, next_reset: datetime) -> None:
        stamp = int(next_reset.timestamp())
        super().__init__(
            "🕒 You've already claimed your daily today! "
            f"Come back <t:{stamp}:R> (at <t:{stamp}:t> your time)."
        )
        self.next_reset = next_reset


class TitleOwned(EconomyError):
    def __init__(self) -> None:
        super().__init__("You already own that title. Show it with /title.")
