"""/help: an overview page plus one page per feature, picked from a menu
(a Components V2 screen: core.layout)."""

from collections import defaultdict

import discord
from discord import app_commands

from butterbot.core import layout
from butterbot.core.checks import is_owner_or_mod_check
from butterbot.core.layout import OwnedLayout
from butterbot.core.views import UNTIL_RESTART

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
    "tft": ("♟️", "TFT", "Ranks, games and leaderboards"),
    "riot": ("🔗", "Riot account", "Link yours: Valorant and TFT show it by default"),
    "emotes": ("😀", "Emotes", "Copy and remove emotes"),
    "moderation": ("🔇", "Moderation", "Mute and unmute"),
    "channels": ("⚙️", "Server settings", "Choose which channels the bot posts in"),
    "info": ("🧰", "Bot info", "Help, ping and invite"),
}


# What /help's menu offers: each section gathers features (keys of CATEGORIES).
SECTIONS = {
    "economy": (
        "💰", "Economy", "Earn, save, bet and steal money",
        ("economy", "work", "gambling", "heist", "lottery", "steal"),
    ),
    "stats": ("🏆", "Stats", "Your profile, stats and the leaderboards", ("stats",)),
    "gaming": ("🎮", "Gaming", "Valorant and TFT ranks and games", ("valorant", "tft", "riot")),
    "server": (
        "🏠", "Server", "Movies, emotes, moderation and where the bot posts",
        ("movies", "emotes", "moderation", "channels"),
    ),
    "bot": ("🧰", "Bot", "Help, ping, invite and patch notes", ("info", "patchnotes")),
}  # fmt: skip
OTHER = ("📁", "Other", "Everything else")


def sections(groups: dict[str, list]) -> dict[str, list[str]]:
    """Each section's features that have commands, in menu order; a feature no
    section names goes in "other" so it's never hidden."""
    found = {
        key: [f for f in features if f in groups]
        for key, (*_, features) in SECTIONS.items()
    }
    named = {f for *_, features in SECTIONS.values() for f in features}
    found["other"] = [f for f in groups if f not in named]
    return {key: features for key, features in found.items() if features}


def section_label(key: str) -> tuple[str, str, str]:
    return SECTIONS[key][:3] if key in SECTIONS else OTHER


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


GETTING_STARTED = (  # shown at the top of the Economy section
    "**🚀 New here? Start with this**\n"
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
    for key, features in sections(groups).items():
        icon, name, about = section_label(key)
        cmds = [c for f in features for c in groups[f]]
        parts = " · ".join(label(f)[1] for f in features)
        lines.append(f"**{icon} {name}** — {about}\n-# {parts} • {count_line(cmds)}")
    total = sum(len(c) for c in groups.values())
    about = f"Butterbot v{version} • " if version else ""
    return [
        layout.heading("📖 Butterbot Help"),
        layout.text(
            "Everything Butterbot can do, by category. Pick one from the "
            "menu to see its commands. New here? Start with 💰 **Economy**."
        ),
        layout.divider(),
        layout.text("\n".join(lines)),
        layout.text(
            "🖱️ **Right-click a member**, then **Apps**: View profile, Stats, "
            "Give money (and Mute, for mods). **Right-click a message** with a "
            "custom emoji, then **Apps** → Copy emoji."
        ),
        layout.small(
            f"{about}{total} commands • Pick a category below, or type / to see them all"
        ),
    ]


def usage(cmd: app_commands.Command) -> str:
    options = " ".join(
        f"<{p.name}>" if p.required else f"[{p.name}]" for p in cmd.parameters
    )
    return f"/{cmd.qualified_name} {options}".strip()


def feature_text(key: str, cmds: list) -> str:
    """One feature's commands under its own small heading."""
    icon, name, about = label(key)
    lines = [f"### {icon} {name}\n-# {about}"]
    for cmd in sorted(cmds, key=lambda c: c.qualified_name):
        tag = restriction(cmd)
        title = f"**`{usage(cmd)}`**" + (f" • {tag}" if tag else "")
        lines.append(f"{title}\n{cmd.description or 'No description'}")
    return "\n".join(lines)


def section_items(key: str, groups: dict[str, list]) -> list:
    icon, name, about = section_label(key)
    features = sections(groups)[key]
    items = [layout.heading(f"{icon} {name}"), layout.text(about)]
    if key == "economy":
        items += [layout.divider(), layout.text(GETTING_STARTED)]
    for feature in features:
        items += [layout.divider(), layout.text(feature_text(feature, groups[feature]))]
    footer = "<required> [optional]"
    if any(restriction(c) == MOD_ONLY for f in features for c in groups[f]):
        footer += f" • {MOD_NOTE}"
    return [*items, layout.small(footer)]


class HelpLayout(OwnedLayout):
    """The overview, or one section's commands, with a menu to switch."""

    def __init__(
        self, owner_id: int, groups: dict[str, list], version: str | None = None
    ) -> None:
        super().__init__(
            owner_id, hint="Run `/help` to open your own.", timeout=UNTIL_RESTART
        )
        self.groups = groups
        self.version = version
        self.key = OVERVIEW

    def draw(self) -> None:
        if self.key == OVERVIEW:
            items = overview_items(self.groups, self.version)
        else:
            items = section_items(self.key, self.groups)
        menu = discord.ui.Select(
            placeholder="Choose a category...", options=self.options()
        )
        menu.callback = self.pick
        self.add_item(layout.card(*items, layout.row(menu)))

    def options(self) -> list[discord.SelectOption]:
        choices = [(OVERVIEW, ("📖", "Overview", "Getting started and every category"))]
        choices += [(key, section_label(key)) for key in sections(self.groups)]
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


def command_groups(tree: app_commands.CommandTree) -> dict[str, list]:
    """Global commands by feature, in the order /help shows them."""
    grouped = defaultdict(list)
    for cmd in tree.walk_commands():
        if isinstance(cmd, app_commands.Command):
            grouped[category_of(cmd)].append(cmd)
    order = list(CATEGORIES)
    return dict(
        sorted(
            grouped.items(),
            key=lambda kv: order.index(kv[0]) if kv[0] in order else len(order),
        )
    )
