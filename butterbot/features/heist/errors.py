"""Things that stop someone joining a heist. Each carries the message they see."""

from butterbot.features.economy.errors import EconomyError


class AlreadyInHeist(EconomyError):
    def __init__(self) -> None:
        super().__init__("❌ You're already in a heist!")


class AlreadyStartedOne(EconomyError):
    def __init__(self) -> None:
        super().__init__(
            "❌ You already started a heist. Wait for it to finish before starting "
            "another one!"
        )


class AlreadyJoined(EconomyError):
    def __init__(self) -> None:
        super().__init__("❌ You already joined the heist!")


class HeistStarted(EconomyError):
    def __init__(self) -> None:
        super().__init__("❌ The heist has already started! You can't join now.")


class BadBet(EconomyError):
    def __init__(self, message: str = "❌ Invalid bet amount.") -> None:
        super().__init__(message)
