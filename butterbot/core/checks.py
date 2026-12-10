"""Who may use owner and moderator commands. Used with @app_commands.check."""

import os

import discord

OWNER_ID = int(os.getenv("OWNER_ID"))


def is_owner(user_id: int, client: discord.Client) -> bool:
    return user_id in (OWNER_ID, client.owner_id)


def is_owner_check(interaction: discord.Interaction) -> bool:
    return is_owner(interaction.user.id, interaction.client)


def is_owner_or_mod_check(interaction: discord.Interaction) -> bool:
    """The bot owner, or anyone who can time out members in this server."""
    if is_owner_check(interaction):
        return True
    member = (
        interaction.guild.get_member(interaction.user.id) if interaction.guild else None
    )
    return bool(member and member.guild_permissions.moderate_members)
