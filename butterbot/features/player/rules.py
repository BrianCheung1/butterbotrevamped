"""/player: reading the owner's fix inputs. No Discord, no database."""

from datetime import timedelta

from butterbot.features.economy.rules import parse_number

UNDO_FOR = timedelta(minutes=10)
MAX_STREAK = 10_000
MAX_WORK_LEVEL = 200


class BadInput(ValueError):
    """What the owner typed can't be used; the message says why."""


def new_amount(text: str, current: int) -> int:
    """'+5k' or '-5k' adds or takes, '1m' sets. Never below zero."""
    text = text.strip()
    sign = text[:1] if text[:1] in "+-" else ""
    amount = parse_number(text[1:] if sign else text)
    if amount is None:
        raise BadInput(f"`{text}` isn't an amount. Try 1m, +5k or -2,500.")
    if sign == "+":
        return current + amount
    if sign == "-":
        if amount > current:
            raise BadInput(f"That's more than the {current:,} there is.")
        return current - amount
    return amount


def whole_number(text: str, low: int, high: int, what: str) -> int:
    text = text.strip().replace(",", "")
    if not text.isdigit() or not low <= int(text) <= high:
        raise BadInput(f"{what} must be a whole number from {low} to {high:,}.")
    return int(text)


def reason_text(text: str) -> str:
    text = " ".join(text.split())
    if len(text) < 3:
        raise BadInput("Give a reason, so the change log says why.")
    return text
