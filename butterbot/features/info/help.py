"""/help: an overview page plus one page per feature, picked from a menu
(a Components V2 screen: core.layout)."""

import discord
from discord import app_commands

from butterbot.core import layout
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.layout import OwnedLayout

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


GETTING_STARTED = (
    "**🚀 Getting started**\n"
    "1. Claim **/daily** every day: the reward grows with your streak.\n"
    "2. Earn with **/mine** and **/fish**, and buy better tools in **/shop**.\n"
    "3. Keep money safe in **/bank**: it earns interest and can't be stolen.\n"
    "4. Try your luck with **/roll**, **/slots**, **/blackjack**, **/heist** "
    "or **/lottery**.\n"
    "5. Check **/stats** and **/leaderboard** to see how you're doing."
)


def count_line(cmds: list) -> str:
    count = f"{len(cmds)} command" + ("" if len(cmds) == 1 else "s")
    mods = sum(1 for c in cmds if restriction(c) == MOD_ONLY)
    if mods == len(cmds):
        count += " • 🛡️ mods only"
    elif mods:
        count += f" • 🛡️ {mods} for mods"
    return count


def overview_items(groups: dict[str, list], version: str | None = None) -> list:
    lines = []
    for key, cmds in groups.items():
        icon, name, about = label(key)
        lines.append(f"**{icon} {name}** — {about}\n-# {count_line(cmds)}")
    total = sum(len(c) for c in groups.values())
    about = f"Butterbot v{version} • " if version else ""
    return [
        layout.heading("📖 Butterbot Help"),
        layout.text(GETTING_STARTED),
        layout.divider(),
        layout.text("\n".join(lines)),
        layout.small(
            f"{about}{total} commands • Pick a category below, or type / to see them all"
        ),
    ]


def usage(cmd: app_commands.Command) -> str:
    options = " ".join(
        f"<{p.name}>" if p.required else f"[{p.name}]" for p in cmd.parameters
    )
    return f"/{cmd.qualified_name} {options}".strip()


def category_items(key: str, cmds: list) -> list:
    icon, name, about = label(key)
    lines = []
    for cmd in sorted(cmds, key=lambda c: c.qualified_name):
        tag = restriction(cmd)
        title = f"**`{usage(cmd)}`**" + (f" • {tag}" if tag else "")
        lines.append(f"{title}\n{cmd.description or 'No description'}")
    footer = "<required> [optional]"
    if any(restriction(c) == MOD_ONLY for c in cmds):
        footer += f" • {MOD_NOTE}"
    return [
        layout.heading(f"{icon} {name}"),
        layout.text(about),
        layout.divider(),
        layout.text("\n\n".join(lines)),
        layout.small(footer),
    ]


class HelpLayout(OwnedLayout):
    """The overview, or one category's commands, with a menu to switch."""

    def __init__(
        self, owner_id: int, groups: dict[str, list], version: str | None = None
    ) -> None:
        super().__init__(owner_id, hint="Run `/help` to open your own.", timeout=180)
        self.groups = groups
        self.version = version
        self.key = OVERVIEW

    def draw(self) -> None:
        if self.key == OVERVIEW:
            items = overview_items(self.groups, self.version)
        else:
            items = category_items(self.key, self.groups[self.key])
        menu = discord.ui.Select(
            placeholder="Choose a category...", options=self.options()
        )
        menu.callback = self.pick
        self.add_item(layout.card(*items, layout.row(menu)))

    def options(self) -> list[discord.SelectOption]:
        choices = [(OVERVIEW, ("📖", "Overview", "Getting started and every category"))]
        choices += [(key, label(key)) for key in self.groups]
        return [
            discord.SelectOption(
                label=name, value=key, emoji=icon, description=about[:100],
                default=key == self.key,
            )
            for key, (icon, name, about) in choices[:25]
        ]  # fmt: skip

    async def pick(self, interaction: discord.Interaction) -> None:
        self.key = interaction.data["values"][0]
        await self.show(interaction)
