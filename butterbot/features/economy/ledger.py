"""The money ledger: why each wallet and bank change happened. No Discord, no SQL.

Every change to a wallet or bank writes one row to money_ledger, so a balance
can always be explained. Work pays on every click, so clicks of the same kind
within MERGE_WITHIN of each other share one row with a count.
"""

from datetime import timedelta
from enum import StrEnum


class Reason(StrEnum):
    ADMIN = "admin"  # set by the bot owner (other_id: who set it)
    DAILY = "daily"
    GIVE = "give"  # other_id: the other player
    DEPOSIT = "deposit"  # wallet -> bank (one row for each)
    WITHDRAW = "withdraw"  # bank -> wallet (one row for each)
    INTEREST = "interest"
    TITLE = "title"  # note: the title
    BET = "bet"  # note: the game
    PAYOUT = "payout"  # stake plus winnings back; note: the game
    REFUND = "refund"  # a bet given back; note: the game
    LOTTERY_TICKETS = "lottery_tickets"  # note: how many
    LOTTERY_WIN = "lottery_win"
    STEAL = "steal"  # a thief's take; other_id: the target
    ROBBED = "robbed"  # other_id: the thief
    CAUGHT = "caught"  # a failed steal, paid to the target
    CAUGHT_THIEF = "caught_thief"  # paid by a caught thief; other_id: the thief
    WORK = "work"  # note: mining or fishing
    TOOL = "tool"  # note: the tool
    BANK_UPGRADE = "bank_upgrade"  # note: the new level


WALLET = "wallet"
BANK = "bank"

MERGED = {Reason.WORK}
MERGE_WITHIN = timedelta(minutes=10)
KEEP_FOR = timedelta(days=90)

LABELS = {
    Reason.ADMIN: "Set by the owner",
    Reason.DAILY: "Daily reward",
    Reason.GIVE: "Gift",
    Reason.DEPOSIT: "Deposit",
    Reason.WITHDRAW: "Withdrawal",
    Reason.INTEREST: "Bank interest",
    Reason.TITLE: "Title",
    Reason.BET: "Bet",
    Reason.PAYOUT: "Winnings",
    Reason.REFUND: "Refunded bet",
    Reason.LOTTERY_TICKETS: "Lottery tickets",
    Reason.LOTTERY_WIN: "Lottery jackpot",
    Reason.STEAL: "Stole",
    Reason.ROBBED: "Robbed",
    Reason.CAUGHT: "Caught stealing",
    Reason.CAUGHT_THIEF: "Caught a thief",
    Reason.WORK: "Work",
    Reason.TOOL: "Tool",
    Reason.BANK_UPGRADE: "Bank upgrade",
}


def label(reason: str) -> str:
    """A reason as players read it. Unknown ones (from older code) as stored."""
    try:
        return LABELS[Reason(reason)]
    except ValueError:
        return reason
