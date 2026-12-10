"""Things that stop a shop or equip action. Each carries the message the user sees."""

from butterbot.features.economy.errors import EconomyError


class UnknownItem(EconomyError):
    def __init__(self) -> None:
        super().__init__("That item isn't in the shop. See what's for sale in /shop.")


class LevelTooLow(EconomyError):
    def __init__(self, stat: str, required: int, current: int, item_name: str) -> None:
        skill = stat.replace("_", " ").capitalize()
        work = "/fish" if "fish" in stat else "/mine"
        super().__init__(
            f"You need **{skill} Level {required}** to buy **{item_name}**, "
            f"but you are **Level {current}** in {skill}.\n"
            f"-# 💡 Level up with {work}"
        )


class AlreadyOwned(EconomyError):
    def __init__(self, item_name: str) -> None:
        super().__init__(f"You already own **{item_name}**.")


class BankMaxed(EconomyError):
    def __init__(self) -> None:
        super().__init__("Your bank is already as big as it gets.")


class NotOwned(EconomyError):
    def __init__(self) -> None:
        super().__init__("You don't own that item yet. Buy it in /shop.")
