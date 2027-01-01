"""/link's card, the "which account?" card, and the lasting stats buttons (/profile's Valorant stats and TFT stats)."""

from collections.abc import Awaitable, Callable

import discord

from butterbot.core import layout
from butterbot.core.embeds import Color, pill
from butterbot.core.layout import OwnedLayout
from butterbot.core.replies import refuse
from butterbot.features.riot.rules import Link

BUTTONS = {"valorant": ("🎯", "Valorant stats"), "tft": ("🧩", "TFT stats")}
PANEL_TIMEOUT = 600  # /link's card: a private message lasts 15 minutes
NOT_LINKED = "Not linked yet. Link yours with `/link name tag`."
HOW = (
    "Leave the name out of `/valorant stats`, `/valorant mmr` and `/tft stats` "
    "to see this account. Linking doesn't prove you own it; it only changes "
    "your own commands."
)


def account_hint(
    command: str, name: str, tag: str, linked: bool = False
) -> layout.Still:
    """What `command` needs when it can't tell whose account to show: no
    Riot ID typed and no link, or half of one typed (`name` or `tag`).
    `linked`: the caller has a link, so leaving both out shows it."""
    if name or tag:  # half a Riot ID: say which half is missing
        missing = "tag" if name else "name"
        first = f"Add the **{missing}** too: a Riot ID has both, like `Sam#NA1`."
    else:
        first = "You haven't linked a Riot account, so say whose to show."
    example_name = name.replace("`", "") or "Sam"  # shown in code
    example_tag = tag.replace("`", "") or "NA1"
    return layout.Still(
        layout.card(
            layout.heading("🎮 Which Riot account?"),
            layout.text(
                f"{first}\n"
                f"- Type it in the command: `{command} name:{example_name} "
                f"tag:{example_tag}`\n"
                + (
                    f"- Or leave both out: `{command}` shows your linked account"
                    if linked
                    else f"- Or link yours once: `/link name:{example_name} "
                    f"tag:{example_tag}`, then `{command}` shows it on its own"
                )
            ),
            layout.small("The tag is the part after # in a Riot ID (Sam#NA1)"),
        )
    )


def ranks(link: Link) -> list[str]:
    """Each game's saved rank, from the leaderboards (no API call)."""
    lines = []
    if link.valorant_rank:
        rr = f" `{link.valorant_rr} RR`" if link.valorant_rr is not None else ""
        lines.append(f"🎯 Valorant {pill(link.valorant_rank)}{rr}")
    if link.tft_rank:
        lp = f" `{link.tft_lp} LP`" if link.tft_lp is not None else ""
        lines.append(f"🧩 TFT {pill(link.tft_rank)}{lp}")
    return lines


def link_lines(link: Link) -> str:
    return "\n".join([f"🔗 **{link.riot_id}**", *ranks(link)])


class LinkPanel(OwnedLayout):
    """/link's private card: the linked account, and Unlink."""

    def __init__(
        self,
        link: Link | None,
        owner_id: int,
        unlink: Callable[[], Awaitable[None]],
        note: str = "",
    ) -> None:
        super().__init__(owner_id, timeout=PANEL_TIMEOUT)
        self.link, self.unlink, self.note = link, unlink, note

    def draw(self) -> None:
        if self.link is None:
            body = [layout.text(self.note or NOT_LINKED)]
        else:
            body = [
                layout.section(
                    link_lines(self.link),
                    layout.button(
                        "Unlink", self._unlink, style=discord.ButtonStyle.red
                    ),
                ),
                layout.small(HOW),
            ]
            if self.note:
                body.insert(0, layout.text(self.note))
        color = Color.SUCCESS if self.link else Color.INFO
        self.add_item(layout.card(layout.heading("Riot account"), *body, color=color))

    async def _unlink(self, interaction: discord.Interaction) -> None:
        await self.unlink()
        self.link, self.note = None, "Unlinked. Your leaderboard spots stay."
        await self.show(interaction)
        self.stop()


class StatsButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"rs:(?P<game>valorant|tft):(?P<user>\d+)",
):
    """A linked player's stats in one game, opened as a new card by whoever
    pressed (on /profile). It works after a restart: all it needs is in its id."""

    def __init__(self, game: str, user_id: int) -> None:
        emoji, label = BUTTONS[game]
        super().__init__(
            discord.ui.Button(
                label=label,
                emoji=emoji,
                style=discord.ButtonStyle.gray,
                custom_id=f"rs:{game}:{user_id}",
            )
        )
        self.game, self.user_id = game, user_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["game"], int(match["user"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        links = interaction.client.riot_links
        if problem := await links.open(self.game, interaction, self.user_id):
            await refuse(interaction, problem)


def stats_buttons(link: Link) -> discord.ui.ActionRow:
    return layout.row(
        StatsButton("valorant", link.user_id), StatsButton("tft", link.user_id)
    )
