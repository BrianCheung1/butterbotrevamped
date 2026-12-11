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


DEV_GUILD = discord.Object(int(os.getenv("DEV_GUILD_ID")))


def owner_command(command):
    """For owner tools: only the bot owner can run it, it's registered only in
    the development server, and it's hidden there from anyone who isn't an
    administrator. Put it above @app_commands.command."""
    from discord import app_commands

    command = app_commands.check(is_owner_check)(command)
    command = app_commands.default_permissions(administrator=True)(command)
    return app_commands.guilds(DEV_GUILD)(command)
