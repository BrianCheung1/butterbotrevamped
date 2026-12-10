"""/help: an overview page plus one page per category, picked from a menu."""

from collections import defaultdict

import discord
from discord import app_commands
from discord.ext import commands

from butterbot.core.embeds import make

OVERVIEW = "overview"  # Discord needs a non-empty option value
CATEGORIES = {
    "economy": ("💰", "Economy", "Wallet, bank, daily rewards and giving money"),
    "gambling": ("🎲", "Gambling", "Dice, slots and blackjack"),
    "work": ("⛏️", "Work & Shop", "Mining, fishing, tools and buffs"),
    "steal": ("🕵️", "Steal", "Rob other players"),
    "heist": ("🦹", "Heist", "Team up to rob the bank"),
    "stats": ("📊", "Stats", "Your stats and the leaderboards"),
    "patchnotes": ("🛠️", "Patch Notes", "What changed in each update"),
    "movies": ("🎬", "Movies", "The server's movie list"),
    "osrs": ("🪓", "OSRS", "Old School RuneScape prices and flips"),
    "valorant": ("🎯", "Valorant", "Ranks, matches and leaderboards"),
    "emotes": ("😀", "Emotes", "Copy and remove emotes"),
    "moderation": ("🔇", "Moderation", "Mute and unmute"),
    "guild": ("⚙️", "Server Settings", "Choose which channels the bot posts in"),
    "development": ("🧰", "Bot Info", "Ping, invite and bot stats"),
    "help": ("📖", "Help", "This menu"),
}


def category_of(command: app_commands.Command) -> str:
    """'butterbot.features.economy.cog' -> 'economy', 'cogs.osrs.price' -> 'osrs'."""
    module = getattr(command.binding, "__module__", "") if command.binding else ""
    parts = module.split(".")
    if module.startswith("butterbot.features.") and len(parts) > 2:
        return parts[2]
    if module.startswith("cogs.") and len(parts) > 1:
        return parts[1]
    return "other"


def label(key: str) -> tuple[str, str, str]:
    return CATEGORIES.get(key, ("📁", key.title(), "Other commands"))


def overview_embed(groups: dict[str, list]) -> discord.Embed:
    embed = make(
        "📖 Butterbot Help",
        description="Pick a category from the menu below to see its commands.",
    )
    for key, cmds in groups.items():
        icon, name, about = label(key)
        embed.add_field(
            name=f"{icon} {name}", value=f"{about}\n-# {len(cmds)} command(s)"
        )
    total = sum(len(c) for c in groups.values())
    embed.set_footer(text=f"{total} commands • Type / to see them all")
    return embed


def category_embed(key: str, cmds: list) -> discord.Embed:
    icon, name, about = label(key)
    lines = []
    for cmd in sorted(cmds, key=lambda c: c.qualified_name):
        options = " ".join(
            f"<{p.name}>" if p.required else f"[{p.name}]" for p in cmd.parameters
        )
        usage = f"/{cmd.qualified_name} {options}".strip()
        lines.append(f"**`{usage}`**\n{cmd.description or 'No description'}")
    embed = make(f"{icon} {name}", description=f"{about}\n\n" + "\n\n".join(lines))
    embed.set_footer(text="<required> [optional]")
    return embed


class HelpView(discord.ui.View):
    def __init__(self, owner_id: int, groups: dict[str, list]) -> None:
        super().__init__(timeout=180)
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

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Use /help to open your own menu.", ephemeral=True
            )
            return False
        return True

    @discord.ui.select(placeholder="Choose a category...")
    async def pick(self, interaction: discord.Interaction, select) -> None:
        key = select.values[0]
        embed = (
            overview_embed(self.groups)
            if key == OVERVIEW
            else category_embed(key, self.groups[key])
        )
        await interaction.response.edit_message(embed=embed, view=self)

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class Help(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def groups(self) -> dict[str, list]:
        grouped = defaultdict(list)
        for cmd in self.bot.tree.walk_commands():
            if isinstance(cmd, app_commands.Command):
                grouped[category_of(cmd)].append(cmd)
        order = list(CATEGORIES)
        return dict(
            sorted(
                grouped.items(),
                key=lambda kv: order.index(kv[0]) if kv[0] in order else len(order),
            )
        )

    @app_commands.command(name="help", description="Browse the bot's commands")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def help_command(self, interaction: discord.Interaction):
        groups = self.groups()
        view = HelpView(interaction.user.id, groups)
        await interaction.response.send_message(embed=overview_embed(groups), view=view)
        view.message = await interaction.original_response()


async def setup(bot):
    await bot.add_cog(Help(bot))
