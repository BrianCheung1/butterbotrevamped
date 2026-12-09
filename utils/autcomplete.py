from discord import app_commands
from discord.ext import commands


async def patch_number_autocomplete(
    interaction: commands.Context,
    current: str,
) -> list[app_commands.Choice[int]]:
    entries = await interaction.client.database.patch_notes_db.get_all_patch_notes()
    entries.sort(key=lambda e: e["timestamp"], reverse=True)

    choices = []
    for i, entry in enumerate(entries):
        display_number = len(entries) - i
        snippet = entry["changes"][:50].strip().replace("\n", " ")
        label = f"Patch #{display_number} - {snippet}"
        choices.append(app_commands.Choice(name=label, value=display_number))

    if current:
        current_lower = current.lower()
        choices = [c for c in choices if current_lower in c.name.lower()]

    return choices[:25]
