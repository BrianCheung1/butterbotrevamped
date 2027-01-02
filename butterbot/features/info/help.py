"""/help: an overview page plus one page per feature, picked from a menu
(a Components V2 screen: core.layout)."""

from collections import defaultdict

import discord
from discord import app_commands

from butterbot.core import embeds, lasting, layout
from butterbot.core.checks import is_owner_or_mod_check

OVERVIEW = "overview"  # Discord needs a non-empty option value
CATEGORIES = {
    "economy": ("💰", "Economy", "Wallet, bank, daily rewards and giving money"),
    "gambling": ("🎲", "Gambling", "Dice, slots and blackjack"),
    "work": ("⛏️", "Work & shop", "Mining, fishing, tools and bank upgrades"),
    "steal": ("🕵️", "Steal", "Rob other players"),
    "heist": ("🦹", "Heist", "Team up to rob the bank"),
    "bets": ("🎯", "Bets", "Pool bets on any question"),
    "lottery": ("🎟️", "Lottery", "A nightly jackpot that grows until someone hits"),
    "stats": ("📊", "Stats", "Your profile, stats and the leaderboards"),
    "patchnotes": ("🛠️", "Patch notes", "What changed in each update"),
    "movies": ("🎬", "Movies", "The server's movie list"),
    "music": ("🎵", "Music", "Play songs from SoundCloud or YouTube in voice"),
    "valorant": ("🎯", "Valorant", "Ranks, matches and leaderboards"),
    "tft": ("♟️", "TFT", "Ranks, games and leaderboards"),
    "riot": ("🔗", "Riot account", "Link yours: Valorant and TFT show it by default"),
    "emotes": ("😀", "Emotes", "Copy and remove emotes"),
    "moderation": ("🔇", "Moderation", "Mute and unmute"),
    "channels": ("⚙️", "Server settings", "Choose which channels the bot posts in"),
    "info": ("🧰", "Bot info", "Help, ping and invite"),
    "activity": ("🃏", "Games", "Daily games everyone plays on the same cards"),
}


# What /help's menu offers: each section gathers features (keys of CATEGORIES).
SECTIONS = {
    "economy": (
        "💰", "Economy", "Earn, save, bet and steal money",
        ("economy", "work", "gambling", "bets", "heist", "lottery", "steal"),
    ),
    "stats": ("🏆", "Stats", "Profile, stats and leaderboards", ("stats",)),
    "gaming": (
        "🎮", "Gaming", "Daily games, Valorant and TFT",
        ("activity", "valorant", "tft", "riot"),
    ),
    "server": (
        "🏠", "Server", "Music, movies, mods and settings",
        ("music", "movies", "emotes", "moderation", "channels"),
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


GETTING_STARTED = (  # shown on the overview
    "**🚀 New here? Start with this**\n"
    "1. Claim **/daily** every day: the reward grows with your streak.\n"
    "2. Earn with **/mine** and **/fish**, and buy better tools in **/shop**.\n"
    "3. Keep money safe in **/bank**: it earns interest and can't be stolen.\n"
    "4. Try your luck with **/roll**, **/slots**, **/blackjack**, **/heist** "
    "or **/lottery**.\n"
    "5. Check **/stats** and **/leaderboard** to see how you're doing."
)


def overview_items(
    groups: dict[str, list], version: str | None = None, servers: int = 0
) -> list:
    """Getting started, then one short line per section (its commands are a
    pick away in the menu, so it fits a phone on one line), then the
    right-click menus."""
    lines = [
        f"**{icon} {name}** — {about}"
        for icon, name, about in map(section_label, sections(groups))
    ]
    total = sum(len(c) for c in groups.values())
    about = f"Butterbot v{version} • " if version else ""
    if servers:
        about += f"In {embeds.plural(servers, 'server')} • "
    return [
        layout.heading("📖 Butterbot Help"),
        layout.text(GETTING_STARTED),
        layout.divider(),
        layout.text("\n".join(lines)),
        layout.divider(),
        layout.text(
            "🖱️ **Right-click a member** → **Apps**: View profile, Stats, Give "
            "money, Valorant stats (and Mute, for mods)\n"
            "🖱️ **Right-click a message** with a custom emoji → **Apps**: Copy emoji"
        ),
        layout.small(
            f"{about}{total} commands • Pick a category below, or type / to see them all"
        ),
    ]


def feature_text(key: str, cmds: list) -> str:
    """One feature's commands under its own small heading, one line each:
    the options show in Discord as you type the command."""
    icon, name, _about = label(key)
    lines = [f"### {icon} {name}"]
    for cmd in sorted(cmds, key=lambda c: c.qualified_name):
        tag = restriction(cmd)
        line = f"**`/{cmd.qualified_name}`** — {cmd.description or 'No description'}"
        lines.append(line + (f" • {tag}" if tag else ""))
    return "\n".join(lines)


def section_items(key: str, groups: dict[str, list]) -> list:
    icon, name, about = section_label(key)
    features = sections(groups)[key]
    items = [layout.heading(f"{icon} {name}"), layout.text(about)]
    for feature in features:
        items += [layout.divider(), layout.text(feature_text(feature, groups[feature]))]
    footer = "Type the command to see its options"
    if any(restriction(c) == MOD_ONLY for f in features for c in groups[f]):
        footer += f" • {MOD_NOTE}"
    return [*items, layout.small(footer)]


HELP_KEY = "help"  # /help's lasting screen (decision 0015)


def help_post(
    owner: int,
    groups: dict[str, list],
    version: str | None,
    key: str = OVERVIEW,
    servers: int = 0,
    invite: str | None = None,
) -> layout.Post:
    """The overview, or one section's commands, with a menu to switch, and on
    the overview an Add to your server link. Lasting: the menu still works
    after a restart (its option is the section it opens)."""
    found = sections(groups)
    if key not in found:
        key = OVERVIEW  # an old menu's section that has no commands now
    items = (
        overview_items(groups, version, servers)
        if key == OVERVIEW
        else section_items(key, groups)
    )
    choices = [(OVERVIEW, ("📖", "Overview", "Getting started and every category"))]
    choices += [(k, section_label(k)) for k in found]
    options = [
        discord.SelectOption(
            label=name, value=k, emoji=icon, description=about[:100],
            default=k == key,
        )
        for k, (icon, name, about) in choices[:25]
    ]  # fmt: skip
    menu = lasting.menu(HELP_KEY, owner, "s", options, "Choose a category...")
    rows = [layout.row(menu)]
    if invite and key == OVERVIEW:
        rows.append(layout.row(layout.button("Add to your server", url=invite)))
    return layout.Post(layout.card(*items, *rows))


def invite_url(app_id: int) -> str:
    """Discord's add-a-bot page for Butterbot (Administrator, by the owner's
    choice)."""
    return discord.utils.oauth_url(
        client_id=app_id,
        permissions=discord.Permissions(administrator=True),
        scopes=("bot", "applications.commands"),
    )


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
