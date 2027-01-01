"""The card a server gets when Butterbot joins: what it does, what to try
first, and that nothing is posted until a mod picks channels. Also the note
the owner gets when the bot joins or leaves a server."""

from collections.abc import Awaitable, Callable

import discord

from butterbot.core import embeds, layout
from butterbot.core.embeds import Color

SETUP_ID = "welcome:setup"  # fixed: the card's buttons work after a restart
HELP_ID = "welcome:help"

Click = Callable[[discord.Interaction], Awaitable[None]]

TRY_FIRST = (
    "**🚀 Try these first**\n"
    "**/daily** — free money every day, more with a streak\n"
    "**/profile** — your wallet, bank and stats\n"
    "**/valorant stats** — anyone's Valorant games (link yours with **/link**)\n"
    "**/movies** — the server's movie list: add, rate and watch together"
)

FOR_MODS = (
    "**🛠️ For mods**\n"
    "Nothing is posted until you pick channels: patch notes, nightly "
    "leaderboards, bank interest and a mod log. Press **Set up channels**, or "
    "use **/settings notifications** any time."
)


class WelcomeCard(layout.LastingLayout):
    """Posted once when the bot joins. Lasting: the card stays in the channel
    for good, so both buttons have fixed custom_ids (cog_load registers one
    copy for old cards' clicks)."""

    def __init__(self, setup: Click, help: Click) -> None:
        super().__init__()
        self.setup, self.help = setup, help
        self.redraw()

    def draw(self) -> None:
        self.add_item(
            layout.card(
                layout.heading("👋 Thanks for adding Butterbot!"),
                layout.text(
                    "Money and games, Valorant and TFT stats, movie nights and "
                    "music, for the whole server."
                ),
                layout.divider(),
                layout.text(TRY_FIRST),
                layout.divider(),
                layout.text(FOR_MODS),
                layout.row(
                    layout.button(
                        "Set up channels",
                        self.setup,
                        emoji="🛠️",
                        style=discord.ButtonStyle.primary,
                        custom_id=SETUP_ID,
                    ),
                    layout.button(
                        "All commands", self.help, emoji="📖", custom_id=HELP_ID
                    ),
                ),
                color=Color.INFO,
            )
        )


def welcome_channel(guild: discord.Guild) -> discord.TextChannel | None:
    """Where the card goes: the server's system channel (Discord's own join
    messages), else the first text channel the bot can post in."""
    me = guild.me
    channels = [guild.system_channel] if guild.system_channel else []
    channels += sorted(guild.text_channels, key=lambda c: c.position)
    for channel in channels:
        perms = channel.permissions_for(me)
        if perms.view_channel and perms.send_messages:
            return channel
    return None


def server_note(
    guild: discord.Guild,
    *,
    joined: bool,
    servers: int,
    added_by: int | None = None,
) -> discord.Embed:
    """For the owner's Servers channel: which server, how big, whose, and
    how many the bot is in now."""
    fact = embeds.fact
    if joined:
        embed = embeds.success("Joined a server", stamped=False)
    else:
        embed = embeds.warning("Left a server", stamped=False)
    since = getattr(guild.me, "joined_at", None) if not joined else None
    return embeds.add_lines(
        embed,
        fact(
            "🏠 Server",
            f"**{discord.utils.escape_markdown(guild.name)}** (`{guild.id}`)",
        ),
        fact("👥 Members", f"**{guild.member_count or 0:,}**"),
        fact("👑 Owner", f"<@{guild.owner_id}>") if guild.owner_id else "",
        fact("➕ Added by", f"<@{added_by}>") if added_by else "",
        fact("⏳ Here since", embeds.date(since)) if since else "",
        fact("🌐 Now in", f"**{embeds.plural(servers, 'server')}**"),
    )
