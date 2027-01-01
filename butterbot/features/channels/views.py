"""The /settings notifications panel (a V2 screen): an overview with a row
and a button per notification, and a page for each one to connect it, move
it, see an example and (for the mod log and leaderboards) choose its events."""

import asyncio
from dataclasses import dataclass, field
from functools import partial

import discord

from butterbot.core import embeds, layout
from butterbot.core.layout import OwnedLayout
from butterbot.core.logger import setup_logger
from butterbot.core.lookup import find_channel
from butterbot.core.notice import Notice
from butterbot.features.channels import rules
from butterbot.features.channels.examples import example_posts
from butterbot.features.channels.rules import ChannelType, State
from butterbot.features.channels.service import ChannelService

logger = setup_logger("Channels")

HINT = "Run `/settings notifications` to open your own panel."
TIMEOUT = 600
POSTABLE = [
    discord.ChannelType.text,
    discord.ChannelType.news,
    discord.ChannelType.public_thread,
    discord.ChannelType.private_thread,
    discord.ChannelType.news_thread,
]


def can_post_in(channel) -> bool:
    """Voice/stage channels and archived threads can't take announcements."""
    if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
        return False
    return not (isinstance(channel, discord.Thread) and channel.archived)


def problem_with(
    channel, me: discord.Member, kind: ChannelType | None = None
) -> str | None:
    """Why the bot can't post `kind` in `channel`, or None if it can."""
    if not can_post_in(channel):
        return (
            f"{channel.mention} can't take notifications: use a text channel "
            "or an open thread."
        )
    missing = rules.missing_permissions(
        channel.permissions_for(me),
        in_thread=isinstance(channel, discord.Thread),
        files=kind is not None and kind.needs_files,
    )
    if missing:
        return (
            f"I can't post in {channel.mention}: I need **{', '.join(missing)}** there."
        )
    return None


def is_public(channel) -> bool:
    """True if @everyone can see the channel."""
    return channel.permissions_for(channel.guild.default_role).view_channel


def channel_of(guild, channel_id: int | None, fetched: dict | None = None):
    """The channel or thread with this id: the server's cache, then `fetched`
    (archived threads aren't cached; see fetch_uncached). None if neither has it."""
    if channel_id is None:
        return None
    found = guild.get_channel_or_thread(channel_id)
    return found if found is not None else (fetched or {}).get(channel_id)


async def fetch_uncached(
    guild, settings: dict[str, int | None], gone: set[int] = frozenset()
) -> dict:
    """The set channels missing from the cache that Discord still has, such
    as archived threads, so the panel doesn't call them deleted. Channels
    already known to be deleted (`gone`) aren't asked about again."""
    missing = [
        channel_id
        for channel_id in set(settings.values()) - {None} - gone
        if guild.get_channel_or_thread(channel_id) is None
    ]
    found = await asyncio.gather(
        *(find_channel(guild, channel_id) for channel_id in missing),
        return_exceptions=True,  # deleted, or hidden from the bot
    )
    return {
        channel_id: channel
        for channel_id, channel in zip(missing, found)
        if not isinstance(channel, BaseException)
    }


@dataclass
class Panel:
    """What both pages show and change: one server's settings, as seen from
    the channel the panel was opened in."""

    service: ChannelService
    guild: discord.Guild
    here: object  # the channel /settings notifications was run in
    settings: dict[str, int | None]
    owner_id: int
    kinds: tuple[ChannelType, ...] = rules.visible_types(owner=False)
    bot: object = None  # for examples that read live data (the leaderboards)
    events: dict[str, frozenset[str]] = field(default_factory=dict)  # by type key
    fetched: dict = field(default_factory=dict)  # see fetch_uncached

    def chosen(self, kind: ChannelType) -> frozenset[str]:
        """The events `kind` posts here; all of them until the server chooses."""
        return self.events.get(kind.key, rules.keys(kind.events))

    def channel(self, kind: ChannelType):
        return channel_of(self.guild, self.settings[kind.key], self.fetched)

    def state(self, kind: ChannelType) -> State:
        return rules.state(self.settings[kind.key], self.channel(kind) is not None)

    def where(self, channel_id: int) -> str:
        return "here" if channel_id == self.here.id else f"in <#{channel_id}>"

    def is_public(self, kind: ChannelType) -> bool:
        """A mods-only notification posting where everyone can see it."""
        channel = self.channel(kind)
        return kind.private and channel is not None and is_public(channel)


PUBLIC_WARNING = "⚠️ Everyone can see this channel: keep it to mods."
# Grey unless it needs fixing: the line beside it says whether it's on.
STYLE = {
    State.ON: discord.ButtonStyle.secondary,
    State.OFF: discord.ButtonStyle.secondary,
    State.GONE: discord.ButtonStyle.danger,
}


def status(panel: Panel, kind: ChannelType, short: bool = False) -> str:
    """Where `kind` posts: one line for the overview (`short`), or the
    page's Status field."""
    state = panel.state(kind)
    if state is State.OFF:
        return "Off"
    if state is State.GONE:
        return (
            "❌ Channel deleted"
            if short
            else "❌ Its channel was deleted: choose another below."
        )
    channel_id = panel.settings[kind.key]
    line = (
        f"On · <#{channel_id}>" if short else f"On · posting {panel.where(channel_id)}"
    )
    chosen = panel.chosen(kind)
    if short and kind.events and chosen != rules.keys(kind.events):
        line += f" · {len(chosen)} of {len(kind.events)} events"
    if panel.is_public(kind):
        line += " · ⚠️ public" if short else f"\n{PUBLIC_WARNING}"
    return line


LABEL = {State.ON: "Change", State.OFF: "Set up", State.GONE: "Fix"}


def _notice(notice: Notice | None) -> list:
    return [layout.text(str(notice))] if notice else []


OWNER_ONLY = "🔒 Owner only"
OWNER_ONLY_NOTE = "Only you see these, as the bot's owner: mods never do"


def overview_items(panel: Panel, notice: Notice | None = None, open_page=None) -> list:
    """Page one: a row per notification with its status and a button beside it.
    Each button runs `open_page(kind, interaction)` (None: greyed, for tests)."""

    def row(kind: ChannelType) -> discord.ui.Section:
        state = panel.state(kind)
        button = layout.button(
            LABEL[state],
            partial(open_page, kind) if open_page else None,
            style=STYLE[state],
        )
        line = f"{kind.emoji} **{kind.name}** {status(panel, kind, short=True)}"
        return layout.section(line, button)

    items = [
        layout.heading("📋 Notifications"),
        *_notice(notice),
        layout.text("Choose what the bot posts, and where."),
        layout.divider(),
        *(row(k) for k in panel.kinds if not k.owner_only),
    ]
    yours = [k for k in panel.kinds if k.owner_only]
    if yours:  # the bot owner's own logs, apart from the server's
        items += [
            layout.divider(),
            layout.text(f"**{OWNER_ONLY}**\n-# {OWNER_ONLY_NOTE}"),
            *(row(k) for k in yours),
        ]
    return items


def page_items(panel: Panel, kind: ChannelType, notice: Notice | None = None) -> list:
    """Page two's text: what it posts, where, and which events."""
    found = [
        layout.heading(f"{kind.emoji} {kind.name}"),
        *_notice(notice),
        layout.text(kind.description),
        *(
            [layout.small(f"{OWNER_ONLY} • {OWNER_ONLY_NOTE}")]
            if kind.owner_only
            else []
        ),
        layout.divider(),
        layout.text(f"**Status**\n{status(panel, kind)}"),
    ]
    if kind.events:
        found.append(
            layout.text(
                f"**Events**\n{rules.events_summary(panel.chosen(kind), kind.events)}"
                "\n-# Tick the events to post in the menu below."
            )
        )
    return found


class NotificationsPanel(OwnedLayout):
    """The overview, or one notification's page (`kind`). On a page: connect it
    here, pick another channel, disconnect it, see an example, and choose its
    events. Every change redraws, so the buttons match the new state."""

    def __init__(self, panel: Panel) -> None:
        super().__init__(panel.owner_id, hint=HINT, timeout=TIMEOUT)
        self.panel = panel
        self.kind: ChannelType | None = None
        self.notice: Notice | None = None
        self.channel_menu: discord.ui.ChannelSelect | None = None
        self.events_menu: discord.ui.Select | None = None

    def draw(self) -> None:
        color = self.notice.color if self.notice else embeds.Color.INFO
        if self.kind is None:
            items = overview_items(self.panel, self.notice, self._open_page)
            self.add_item(layout.card(*items, color=color))
            return
        self.add_item(
            layout.card(
                *page_items(self.panel, self.kind, self.notice),
                *self._controls(),
                color=color,
            )
        )

    def _controls(self) -> list:
        panel, kind = self.panel, self.kind
        channel_id = panel.settings[kind.key]
        green, red = discord.ButtonStyle.success, discord.ButtonStyle.danger
        buttons = []
        if channel_id != panel.here.id:
            connect = "Connect here" if channel_id is None else "Move here"
            buttons.append(
                layout.button(connect, self._connect_here, emoji="📌", style=green)
            )
        if channel_id is not None:
            buttons.append(
                layout.button("Disconnect", self._disconnect, emoji="✖️", style=red)
            )
        buttons.append(layout.button("Example", self._example, emoji="👀"))
        buttons.append(layout.button("Back", self._back, emoji="⬅️"))
        self.channel_menu = discord.ui.ChannelSelect(
            placeholder="Post in another channel…", channel_types=POSTABLE
        )
        self.channel_menu.callback = self._choose_channel
        rows = [layout.row(*buttons), layout.row(self.channel_menu)]

        self.events_menu = None
        if kind.events:
            self.events_menu = discord.ui.Select(
                placeholder="Choose the events to post…",
                min_values=0,
                max_values=len(kind.events),
                options=[
                    discord.SelectOption(
                        label=e.name,
                        value=e.key,
                        emoji=e.emoji,
                        default=e.key in panel.chosen(kind),
                    )
                    for e in kind.events
                ],
            )
            self.events_menu.callback = self._choose_events
            rows.append(layout.row(self.events_menu))
        return rows

    async def _refresh(
        self, interaction: discord.Interaction, notice: Notice | None = None
    ) -> None:
        """Show the current page again with a one-line result."""
        self.notice = notice
        try:
            await self.show(interaction)
        finally:
            self.notice = None  # once only

    async def _open_page(
        self, kind: ChannelType, interaction: discord.Interaction
    ) -> None:
        self.kind = kind
        await self._refresh(interaction)

    async def _move(self, channel) -> Notice:
        """Post this notification in `channel`, or say why not."""
        kind, panel = self.kind, self.panel
        problem = problem_with(channel, panel.guild.me, kind)
        if problem:
            return Notice.failure(problem)
        before = panel.settings[kind.key]
        await panel.service.connect(panel.guild.id, kind.key, channel.id)
        panel.settings[kind.key] = channel.id
        moved = f" (moved from <#{before}>)" if before and before != channel.id else ""
        return Notice.success(
            f"Connected {panel.where(channel.id)}{moved}. Nothing was posted there."
        )

    async def _connect_here(self, interaction: discord.Interaction) -> None:
        await self._refresh(interaction, await self._move(self.panel.here))

    async def _disconnect(self, interaction: discord.Interaction) -> None:
        panel, kind = self.panel, self.kind
        await panel.service.disconnect(panel.guild.id, kind.key)
        panel.settings[kind.key] = None
        await self._refresh(
            interaction,
            Notice.info(
                f"⚪ Disconnected: nothing more from {kind.name} will be posted."
            ),
        )

    async def _choose_channel(self, interaction: discord.Interaction) -> None:
        picked = self.channel_menu.values[0]
        channel = self.panel.guild.get_channel_or_thread(picked.id)
        if channel is None:
            notice = Notice.failure(f"I can't see {picked.mention}.")
        else:
            notice = await self._move(channel)
        await self._refresh(interaction, notice)

    async def _example(self, interaction: discord.Interaction) -> None:
        """This notification, as an example, only for you."""
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            found = await example_posts(self.kind.key, self.panel.bot, self.panel.guild)
        except Exception:  # an example is never worth failing the panel over
            logger.exception(f"Couldn't build the {self.kind.key} examples")
            found = []
        if not found:
            found = [embeds.info(f"There's no example of {self.kind.name} yet.")]
        # A V2 card can't share a message with embeds: each goes on its own.
        cards = [f for f in found if isinstance(f, discord.ui.LayoutView)]
        if found_embeds := [f for f in found if isinstance(f, discord.Embed)]:
            await interaction.followup.send(embeds=found_embeds[:10], ephemeral=True)
        for card in cards:
            await interaction.followup.send(view=card, ephemeral=True)

    async def _choose_events(self, interaction: discord.Interaction) -> None:
        panel = self.panel
        chosen = frozenset(self.events_menu.values)
        await panel.service.set_events(panel.guild.id, self.kind.key, chosen)
        panel.events[self.kind.key] = chosen
        await self._refresh(interaction, Notice.success("Saved."))

    async def _back(self, interaction: discord.Interaction) -> None:
        self.kind = None
        await self._refresh(interaction)
