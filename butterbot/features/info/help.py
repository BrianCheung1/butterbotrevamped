"""/help: an overview page plus one page per feature, picked from a menu."""

import discord
from discord import app_commands

from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.embeds import make
from butterbot.core.views import OwnedView

OVERVIEW = "overview"  # Discord needs a non-empty option value
CATEGORIES = {
    "economy": ("💰", "Economy", "Wallet, bank, daily rewards and giving money"),
    "gambling": ("🎲", "Gambling", "Dice, slots and blackjack"),
    "work": ("⛏️", "Work & shop", "Mining, fishing, tools and bank upgrades"),
    "steal": ("🕵️", "Steal", "Rob other players"),
    "heist": ("🦹", "Heist", "Team up to rob the bank"),
    "lottery": ("🎟️", "Lottery", "A nightly jackpot that grows until someone hits"),
    "stats": ("📊", "Stats", "Your profile, stats and the leaderboards"),
    "patchnotes": ("🛠️", "Patch notes", "What changed in each update"),
    "movies": ("🎬", "Movies", "The server's movie list"),
    "valorant": ("🎯", "Valorant", "Ranks, matches and leaderboards"),
    "emotes": ("😀", "Emotes", "Copy and remove emotes"),
    "moderation": ("🔇", "Moderation", "Mute and unmute"),
    "channels": ("⚙️", "Server settings", "Choose which channels the bot posts in"),
    "info": ("🧰", "Bot info", "Help, ping and invite"),
}


def category_of(command: app_commands.Command) -> str:
    """'butterbot.features.economy.cog' -> 'economy'."""
    module = getattr(command.binding, "__module__", "") if command.binding else ""
    parts = module.split(".")
    if module.startswith("butterbot.features.") and len(parts) > 2:
        return parts[2]
    return "other"


MOD_ONLY = "🛡️ Mods only"
MOD_NOTE = "🛡️ Mods only: needs the Timeout Members permission"


def restriction(command: app_commands.Command) -> str | None:
    """Who can use it, when not everyone: mods (the moderator check), a named
    group (extras["only"]) or a named permission (extras["needs"])."""
    checks = list(command.checks) + list(getattr(command.parent, "checks", []))
    if is_owner_or_mod_check in checks:
        return MOD_ONLY
    if only := command.extras.get("only"):
        return f"🛡️ {only}"
    if needs := command.extras.get("needs"):
        return f"🔒 Needs {needs}"
    return None


def label(key: str) -> tuple[str, str, str]:
    return CATEGORIES.get(key, ("📁", key.title(), "Other commands"))


def overview_embed(
    groups: dict[str, list], version: str | None = None
) -> discord.Embed:
    embed = make(
        "📖 Butterbot Help",
        description=(
            "**🚀 Getting started**\n"
            "1. Claim **/daily** every day: the reward grows with your streak.\n"
            "2. Earn with **/mine** and **/fish**, and buy better tools in "
            "**/shop**.\n"
            "3. Keep money safe in **/bank**: it earns interest and can't be "
            "stolen.\n"
            "4. Try your luck with **/roll**, **/slots**, **/blackjack**, "
            "**/heist** or **/lottery**.\n"
            "5. Check **/stats** and **/leaderboard** to see how you're doing.\n\n"
            "Pick a category from the menu below to see its commands."
        ),
    )
    for key, cmds in groups.items():
        icon, name, about = label(key)
        count = f"{len(cmds)} command(s)"
        mods = sum(1 for c in cmds if restriction(c) == MOD_ONLY)
        if mods == len(cmds):
            count += " • 🛡️ mods only"
        elif mods:
            count += f" • 🛡️ {mods} for mods"
        embed.add_field(name=f"{icon} {name}", value=f"{about}\n-# {count}")
    total = sum(len(c) for c in groups.values())
    about = f"Butterbot v{version} • " if version else ""
    embed.set_footer(text=f"{about}{total} commands • Type / to see them all")
    return embed


def category_embed(key: str, cmds: list) -> discord.Embed:
    icon, name, about = label(key)
    lines = []
    for cmd in sorted(cmds, key=lambda c: c.qualified_name):
        options = " ".join(
            f"<{p.name}>" if p.required else f"[{p.name}]" for p in cmd.parameters
        )
        usage = f"/{cmd.qualified_name} {options}".strip()
        tag = restriction(cmd)
        title = f"**`{usage}`**" + (f" • {tag}" if tag else "")
        lines.append(f"{title}\n{cmd.description or 'No description'}")
    embed = make(f"{icon} {name}", description=f"{about}\n\n" + "\n\n".join(lines))
    footer = "<required> [optional]"
    if any(restriction(c) == MOD_ONLY for c in cmds):
        footer += f" • {MOD_NOTE}"
    embed.set_footer(text=footer)
    return embed


class HelpView(OwnedView):
    def __init__(self, owner_id: int, groups: dict[str, list]) -> None:
        super().__init__(owner_id, hint="Run `/help` to open your own.", timeout=180)
        self.owner_id = owner_id
        self.groups = groups
        self.message: discord.Message | None = None
        options = [discord.SelectOption(label="Overview", value=OVERVIEW, emoji="📖")]
        for key in groups:
            icon, name, about = label(key)
            options.append(
                discord.SelectOption(
                    label=name, value=key, emoji=icon, description=about[:100]
                )
            )
        self.pick.options = options[:25]

    @discord.ui.select(placeholder="Choose a category...")
    async def pick(self, interaction: discord.Interaction, select) -> None:
        key = select.values[0]
        embed = (
            overview_embed(self.groups)
            if key == OVERVIEW
            else category_embed(key, self.groups[key])
        )
        await interaction.response.edit_message(embed=embed, view=self)
