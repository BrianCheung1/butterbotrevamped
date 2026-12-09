"""Things that stop a shop or equip action. Each carries the message the user sees."""

from datetime import datetime

from butterbot.features.economy.errors import EconomyError


class UnknownItem(EconomyError):
    def __init__(self) -> None:
        super().__init__("Item not found.")


class LevelTooLow(EconomyError):
    def __init__(self, stat: str, required: int, current: int, item_name: str) -> None:
        skill = stat.replace("_", " ").capitalize()
        super().__init__(
            f"You need **{skill} Level {required}** to buy **{item_name}**, "
            f"but you are **Level {current}** in {skill}."
        )


class AlreadyOwned(EconomyError):
    def __init__(self, item_name: str) -> None:
        super().__init__(f"You already own **{item_name}**.")


class StrongerBuffActive(EconomyError):
    def __init__(self, expires_at: datetime) -> None:
        super().__init__(
            "You already have a stronger or equal boost active until "
            f"<t:{int(expires_at.timestamp())}:f>."
        )


class NotOwned(EconomyError):
    def __init__(self) -> None:
        super().__init__("❌ You do not own this item.")
