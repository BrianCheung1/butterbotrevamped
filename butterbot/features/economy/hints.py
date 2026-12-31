"""Next steps for a player who's short of money.

A refusal like "you don't have enough money" ends with one small line that
fits the player: money in their bank to withdraw, /daily if it's ready (or
when it will be), else /mine and /fish. Money screens point the same way:
your own /balance and /bank always, /daily to /mine and /fish, and /mine and
/fish to /daily while it's ready.
"""

from datetime import datetime

import discord

from butterbot.core.clock import from_db_time, utcnow
from butterbot.core.embeds import money, relative
from butterbot.core.replies import refuse
from butterbot.features.economy import rules
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.repository import EconomyRepository


def money_hint(bank_balance: int, daily_at: datetime | None, now: datetime) -> str:
    """`daily_at`: when /daily can next be claimed; None or past means now."""
    if bank_balance > 0:
        first = f"You have {money(bank_balance)} in /bank"
    else:
        first = "Earn money with /mine or /fish"
    if daily_at is None or daily_at <= now:
        daily = "/daily is ready"
    else:
        daily = f"/daily {relative(daily_at)}"
    return rules.tip(f"{first} • {daily}")


async def money_hint_for(
    economy: EconomyRepository, user_id: int, now: datetime | None = None
) -> str:
    now = now or utcnow()
    bank = await economy.bank(user_id)
    ready = await daily_ready(economy, user_id, now)
    return money_hint(bank.balance, None if ready else rules.next_reset(now), now)


async def daily_ready(
    economy: EconomyRepository, user_id: int, now: datetime | None = None
) -> bool:
    """True when the player can claim /daily now."""
    last = from_db_time((await economy.daily_state(user_id)).last_claim)
    return rules.daily_ready(last, now or utcnow())


async def explain(economy: EconomyRepository, user_id: int, error: EconomyError) -> str:
    """The error's message, plus a money hint when it's about money."""
    if not error.needs_money:
        return error.message
    return f"{error.message}\n{await money_hint_for(economy, user_id)}"


async def refuse_economy_error(
    economy: EconomyRepository, interaction: discord.Interaction, error: Exception
) -> bool:
    """Answer an EconomyError with its refusal (and a money hint), privately.
    False for any other error, which the bot's global handler deals with."""
    original = getattr(error, "original", error)
    if not isinstance(original, EconomyError):
        return False
    interaction.extras["error_handled"] = True
    await refuse(interaction, await explain(economy, interaction.user.id, original))
    return True


class EconomyRefusals:
    """Cog mixin: EconomyErrors from its commands become private refusals.

    class Gambling(EconomyRefusals, commands.Cog): ...
    """

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await refuse_economy_error(self.bot.economy.repo, interaction, error)
