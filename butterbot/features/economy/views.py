"""Embeds for wallets, the bank, /give and /daily."""

import discord

from butterbot.core import embeds
from butterbot.core.embeds import Color, Icon, money, signed
from butterbot.features.economy import rules
from butterbot.features.economy.repository import BankAccount, Moved
from butterbot.features.economy.service import DailyClaim, Profile

STREAK_GOAL = rules.STREAK_BONUS_DAYS  # the bar fills as the bonus grows


def profile_embed(user: discord.abc.User, profile: Profile) -> discord.Embed:
    embed = embeds.info(f"{Icon.WALLET} Balance", user=user)
    bank = profile.bank
    embed.add_field(
        name=f"{Icon.WALLET} Wallet", value=f"**{money(profile.wallet)}**", inline=True
    )
    embed.add_field(
        name=f"{Icon.BANK} Bank (Level {bank.level})",
        value=embeds.bank_line(bank.balance, bank.cap),
        inline=True,
    )
    embed.add_field(
        name=f"{Icon.NET_WORTH} Net Worth",
        value=f"**{money(profile.net_worth)}**",
        inline=True,
    )
    embed.add_field(
        name=f"{Icon.STREAK} Daily Streak",
        value=f"{profile.streak} day(s)",
        inline=True,
    )
    return embed


def transfer_embed(
    user: discord.abc.User, action: str, moved: Moved, bank: BankAccount
) -> discord.Embed:
    """A deposit or withdrawal: what moved and both balances before → after."""
    depositing = action == "Deposit"
    arrow = "➡️ into your bank" if depositing else "⬅️ out of your bank"
    embed = embeds.success(
        f"{action} complete",
        description=f"Moved **{money(moved.amount)}** {arrow}.",
        user=user,
    )
    change = moved.amount if depositing else -moved.amount
    return embeds.add_balance(
        embed,
        wallet=moved.wallet,
        before=moved.wallet + change,
        bank=moved.bank,
        bank_cap=bank.cap,
        bank_before=moved.bank - change,
    )


def give_embed(
    giver: discord.abc.User,
    receiver: discord.abc.User,
    amount: int,
    giver_wallet: int,
    receiver_wallet: int,
) -> discord.Embed:
    embed = embeds.success(
        "Money sent",
        description=f"{giver.mention} gave **{money(amount)}** to {receiver.mention}.",
        user=giver,
    )
    embed.add_field(
        name=f"{Icon.WALLET} Your wallet",
        value=embeds.wallet_line(giver_wallet, giver_wallet + amount),
        inline=True,
    )
    embed.add_field(
        name=f"{Icon.WALLET} {receiver.display_name}'s wallet",
        value=embeds.wallet_line(receiver_wallet, receiver_wallet - amount),
        inline=True,
    )
    return embed


def set_balance_embed(user: discord.abc.User, amount: int) -> discord.Embed:
    return embeds.success(
        "Balance set",
        description=f"{user.mention}'s wallet is now **{money(amount)}**.",
    )


def daily_embed(user: discord.abc.User, claim: DailyClaim) -> discord.Embed:
    embed = embeds.success(
        f"{Icon.GIFT} Daily reward claimed",
        description=f"You received **{money(claim.total)}**!",
        user=user,
    )
    embed.add_field(
        name="Reward",
        value=(
            f"Base: {money(claim.base)}\n"
            f"Streak bonus: {signed(claim.bonus)}\n"
            f"**Total: {money(claim.total)}**"
        ),
        inline=True,
    )
    _, next_bonus = rules.daily_reward(claim.streak)
    maxed = claim.streak > STREAK_GOAL
    embed.add_field(
        name=f"{Icon.STREAK} Streak: {claim.streak} day(s)",
        value=(
            f"`{embeds.progress_bar(min(claim.streak, STREAK_GOAL), STREAK_GOAL)}`\n"
            + (
                "Max bonus reached!"
                if maxed
                else f"Tomorrow: **{money(rules.DAILY_BASE + next_bonus)}**"
            )
        ),
        inline=True,
    )
    embed.add_field(
        name=f"{Icon.WALLET} Wallet",
        value=embeds.wallet_line(claim.balance, claim.balance - claim.total),
        inline=True,
    )
    embed.add_field(
        name=f"{Icon.TIME} Next claim",
        value=f"{embeds.relative(claim.next_claim_at)} ({embeds.clock(claim.next_claim_at)})",
        inline=False,
    )
    if claim.streak_reset:
        embed.color = Color.WARNING
        embed.set_footer(text="⚠️ You missed a day, so your streak started over.")
    return embed


def interest_embed(count: int) -> discord.Embed:
    return embeds.success(
        f"{Icon.BANK} Daily interest paid",
        description=f"**{count}** bank account(s) earned interest today.",
    )


def streak_reminder_embed(streak: int) -> discord.Embed:
    return embeds.warning(
        "Your streak is about to break",
        description=(
            f"{Icon.STREAK} Your **{streak}-day** daily streak ends in a few hours "
            "(at midnight UTC). Use `/daily` before then to keep it going!"
        ),
    )
