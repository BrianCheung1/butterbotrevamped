"""Who may use owner and moderator commands. Used with @app_commands.check."""

import os

import discord


def owners(app: discord.AppInfo | None) -> set[int]:
    """The bot's owners: whoever owns its Developer Portal app (a team's admins
    and developers), plus OWNER_ID from .env when it's set. main.py sets them on
    the bot at login. Only OWNER_ID before login (tests)."""
    found = set()
    value = os.getenv("OWNER_ID", "").strip()
    if value.isdigit():
        found.add(int(value))
    if app is None:
        return found
    if app.team:
        allowed = (discord.TeamMemberRole.admin, discord.TeamMemberRole.developer)
        return found | {m.id for m in app.team.members if m.role in allowed}
    return found | {app.owner.id}


def is_owner(user_id: int, client: discord.Client) -> bool:
    return user_id in (getattr(client, "owner_ids", None) or ())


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


def _dev_guild() -> discord.Object:
    value = os.getenv("DEV_GUILD_ID")
    if not value or not value.isdigit():
        raise RuntimeError(
            "DEV_GUILD_ID is missing from .env: set it to your dev server's id "
            "(owner tools are registered only there)"
        )
    return discord.Object(int(value))


DEV_GUILD = _dev_guild()


OWNER_TAG = "🔒 Owner only: "  # starts an owner tool's description in Discord's list
DEV_MOD_TAG = "🛡️ Mods: "  # a dev-server tool mods can use too


def owner_command(command):
    """For owner tools: only the bot owner can run it, it's registered only in
    the development server, it's hidden there from anyone who isn't an
    administrator, and its description starts with OWNER_TAG, so the command
    list shows it's yours. Put it above @app_commands.command."""
    from discord import app_commands

    command.description = OWNER_TAG + command.description

    command = app_commands.check(is_owner_check)(command)
    command = app_commands.default_permissions(administrator=True)(command)
    return app_commands.guilds(DEV_GUILD)(command)
