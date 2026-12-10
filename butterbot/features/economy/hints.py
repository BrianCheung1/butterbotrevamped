"""Next steps for a player who's short of money.

A refusal like "you don't have enough money" ends with one small line that
fits the player: money in their bank to withdraw, /daily if it's ready (or
when it will be), else /mine and /fish.
"""

from datetime import datetime

import discord

from butterbot.core.clock import from_db_time, utcnow
from butterbot.core.embeds import error_embed, money, relative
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
    return f"-# 💡 {first} • {daily}"


async def money_hint_for(
    economy: EconomyRepository, user_id: int, now: datetime | None = None
) -> str:
    now = now or utcnow()
    bank = await economy.bank(user_id)
    last = from_db_time((await economy.daily_state(user_id)).last_claim)
    daily_at = rules.next_reset(now) if last and last.date() == now.date() else None
    return money_hint(bank.balance, daily_at, now)


async def explain(economy: EconomyRepository, user_id: int, error: EconomyError) -> str:
    """The error's message, plus a money hint when it's about money."""
    if not error.needs_money:
        return error.message
    return f"{error.message}\n{await money_hint_for(economy, user_id)}"


async def refusal_embed(
    economy: EconomyRepository, user_id: int, error: EconomyError
) -> discord.Embed:
    return error_embed(await explain(economy, user_id, error))


async def refuse(
    economy: EconomyRepository, interaction: discord.Interaction, error: Exception
) -> bool:
    """Answer a command that raised an EconomyError with its refusal (and a
    money hint), replacing the reply if there is one. False for any other
    error, which the bot's global handler deals with."""
    original = getattr(error, "original", error)
    if not isinstance(original, EconomyError):
        return False
    interaction.extras["error_handled"] = True
    embed = await refusal_embed(economy, interaction.user.id, original)
    if interaction.response.is_done():
        await interaction.edit_original_response(content=None, embed=embed, view=None)
    else:
        await interaction.response.send_message(embed=embed, ephemeral=True)
    return True


class EconomyRefusals:
    """Cog mixin: EconomyErrors from its commands become private refusals.

    class Gambling(EconomyRefusals, commands.Cog): ...
    """

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await refuse(self.bot.economy.repo, interaction, error)
