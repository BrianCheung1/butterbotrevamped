"""Stand-ins for Discord objects that record what the bot did with them.

    i = FakeInteraction(FakeUser(7))
    await view.some_button.callback(i)
    assert i.edits[-1]["embed"].title == "..."

Each list holds the keyword arguments of one call, oldest first.
"""

from types import SimpleNamespace

import discord

from butterbot.core.clock import utcnow


class FakeUser:
    def __init__(self, user_id: int = 1, name: str = "Tester") -> None:
        self.id = user_id
        self.name = self.display_name = name
        self.mention = f"<@{user_id}>"
        self.accent_color = None
        self.bot = False
        self.display_avatar = SimpleNamespace(url="https://example.com/a.png")


class DmUser(FakeUser):
    """A user whose DMs are kept in `dms`, or closed (`fail`)."""

    def __init__(self, user_id: int, fail: bool = False) -> None:
        super().__init__(user_id)
        self.fail, self.dms = fail, []

    async def send(self, **kwargs) -> None:
        if self.fail:
            raise http_error("Cannot send messages to this user")
        self.dms.append(kwargs)


class FakeMessage:
    def __init__(self, message_id: int = 1) -> None:
        self.id = message_id
        self.edits: list[dict] = []
        self.deleted = False
        self.replies: list[dict] = []
        self.flags = SimpleNamespace(loading=False, ephemeral=False)
        self.jump_url = f"https://discord.com/channels/1/1/{message_id}"

    async def edit(self, **kwargs) -> None:
        self.edits.append(kwargs)

    async def delete(self) -> None:
        self.deleted = True

    async def reply(self, **kwargs) -> "FakeMessage":
        self.replies.append(kwargs)
        FakeInteraction.next_message_id += 1
        return FakeMessage(FakeInteraction.next_message_id)


class FakeChannel:
    """A text channel. `fail`: an exception every send raises."""

    def __init__(self, channel_id: int = 1, fail: Exception | None = None) -> None:
        self.id = channel_id
        self.mention = f"<#{channel_id}>"
        self.fail = fail
        self.sent: list[dict] = []
        self.messages: dict[int, FakeMessage] = {}

    async def send(self, **kwargs) -> FakeMessage:
        if self.fail:
            raise self.fail
        self.sent.append(kwargs)
        return FakeMessage(len(self.sent))

    def get_partial_message(self, message_id: int) -> FakeMessage:
        return self.messages.setdefault(message_id, FakeMessage(message_id))


class FakeResponse:
    def __init__(self, interaction: "FakeInteraction") -> None:
        self._i = interaction
        self._done = False
        self.type = None  # what the bot answered with, as in discord.py

    def is_done(self) -> bool:
        return self._done

    async def send_message(self, content=None, **kwargs) -> None:
        self._done = True
        self.type = discord.InteractionResponseType.channel_message
        self._i.sent.append({"content": content, **kwargs} if content else kwargs)

    async def edit_message(self, **kwargs) -> None:
        self._done = True
        self.type = discord.InteractionResponseType.message_update
        self._i.edits.append(kwargs)

    async def defer(self, *, update: bool = False, **kwargs) -> None:
        """update=True: a button's silent defer (the panel stays); otherwise a
        command's "thinking..." message."""
        self._done = True
        kind = "deferred_message_update" if update else "deferred_channel_message"
        self.type = discord.InteractionResponseType[kind]
        self._i.deferred = True
        self._i.defer_options = kwargs  # e.g. ephemeral=True, thinking=True

    async def send_modal(self, modal) -> None:
        self._done = True
        self._i.modals.append(modal)


class FakeInteraction:
    """A button press, menu pick or command by `user`. `values`: what was
    picked from a select menu."""

    next_message_id = 100

    def __init__(self, user=None, channel=None, values=None) -> None:
        self.user = user if user is not None else FakeUser()
        self.channel = channel
        self.channel_id = getattr(channel, "id", None)
        self.guild = getattr(channel, "guild", None)
        self.data = {"values": values or []}
        self.extras: dict = {}
        self.token = f"token-{id(self)}"  # the interaction's webhook token
        self.created_at = utcnow()  # when the command or click happened
        self.sent: list[dict] = []  # response.send_message
        self.edits: list[dict] = []  # response.edit_message
        self.followups: list[dict] = []  # followup.send
        self.followup_messages: list = []  # the messages those sent
        self.original_edits: list[dict] = []  # edit_original_response
        self.modals: list = []
        self.deferred = False
        self.defer_options: dict = {}
        self.original_deleted = False
        self.message = None  # the message a button is on
        self._original: FakeMessage | None = None
        self.response = FakeResponse(self)
        self.followup = SimpleNamespace(send=self._followup)

    async def _followup(self, content=None, **kwargs) -> FakeMessage:
        self.followups.append({"content": content, **kwargs} if content else kwargs)
        FakeInteraction.next_message_id += 1
        message = FakeMessage(FakeInteraction.next_message_id)
        self.followup_messages.append(message)
        return message

    async def edit_original_response(self, **kwargs) -> FakeMessage:
        self.original_edits.append(kwargs)
        FakeInteraction.next_message_id += 1
        return FakeMessage(FakeInteraction.next_message_id)

    def is_guild_integration(self) -> bool:
        """The bot is in the server (not only installed by the user)."""
        return self.guild is not None

    async def delete_original_response(self) -> None:
        self.original_deleted = True

    async def original_response(self) -> FakeMessage:
        """The command's reply: the same message each time, as on Discord."""
        if self._original is None:
            FakeInteraction.next_message_id += 1
            self._original = FakeMessage(FakeInteraction.next_message_id)
        message = self._original
        thinking = discord.InteractionResponseType.deferred_channel_message
        message.flags.loading = self.response.type is thinking and not self.followups
        return message


BOT_OWNER = 1  # the bot owner FakeBot reports


class FakeBot:
    """The bot's services (the same build_services main.py uses) over a test
    database, with seeded dice.

    Give a cog this as its bot to run its real commands and buttons:
    `await cog.roll.callback(cog, interaction, "100")`.
    """

    def __init__(self, db, seed: int = 1) -> None:
        from butterbot.core.uptime import Uptime
        from butterbot.services import build_services

        self.database = db
        self.uptime = Uptime(db)
        services = build_services(db, self.uptime, seed)
        for name, service in vars(services).items():
            setattr(self, name, service)
        self.active_blackjack_players: set[int] = set()
        self.user = FakeUser(999, "Butterbot")
        self.guilds: list = []
        self.version: str | None = "1.17.0"
        self.owner_ids = {BOT_OWNER}  # main.py reads them from the app at login
        self.application_id = None  # not logged in: start_jobs starts nothing
        self.dynamic_items: set = set()  # lasting buttons (core.pagination.lasting)

    def add_dynamic_items(self, *items) -> None:
        self.dynamic_items.update(items)

    async def wallet(self, user_id: int) -> int:
        return await self.economy.repo.wallet(user_id)

    def get_guild(self, guild_id: int):
        return next((g for g in self.guilds if g.id == guild_id), None)


class FakeGuild:
    """A server with these members."""

    def __init__(self, *members, guild_id: int = 1) -> None:
        self.id = guild_id
        self.members = list(members)

    def get_member(self, user_id: int):
        return next((m for m in self.members if m.id == user_id), None)


def http_error(
    text: str = "no", status: int = 403, kind: type = discord.HTTPException
) -> discord.HTTPException:
    """An error as Discord would raise it: `kind` is HTTPException, Forbidden, ..."""
    return kind(SimpleNamespace(status=status, reason=""), text)


# ---------------- Driving views ----------------


def items(view) -> list:
    """Every item on a view, including those inside a layout's cards and rows."""
    return list(view.walk_children())


def layout_text(view_or_items) -> str:
    """All the text a V2 screen (core.layout) or a list of its items shows."""
    found = []
    for item in (
        [view_or_items] if hasattr(view_or_items, "to_components") else view_or_items
    ):
        found += [item, *getattr(item, "walk_children", list)()]
    return "\n".join(i.content for i in found if isinstance(i, discord.ui.TextDisplay))


def _control(item):
    """The button or menu itself: a lasting one (a DynamicItem) wraps it."""
    return getattr(item, "item", item)


async def press(view, label: str, interaction: "FakeInteraction") -> None:
    """Click the view's button with this label, as Discord would."""
    button = next(
        (c for c in items(view) if getattr(_control(c), "label", None) == label), None
    )
    assert button is not None, f"no {label!r} button on the view"
    assert not _control(button).disabled, f"the {label!r} button is disabled"
    await button.callback(interaction)


async def press_as(view, label: str, interaction: "FakeInteraction") -> None:
    """Click the button with this label as Discord dispatches it: the view's
    owner check first (someone else may get a copy, or a refusal), then the
    button if the check lets it through."""
    button = next(
        (c for c in items(view) if getattr(_control(c), "label", None) == label), None
    )
    assert button is not None, f"no {label!r} button on the view"
    interaction.data["custom_id"] = _control(button).custom_id
    if await view.interaction_check(interaction):
        await button.callback(interaction)


def redrawn(interaction: "FakeInteraction"):
    """The screen a click on a lasting screen (core.lasting) drew."""
    assert interaction.original_edits, "the click drew nothing"
    return interaction.original_edits[-1]["view"]


async def pick(view, value: str, interaction: "FakeInteraction") -> None:
    """Choose `value` in whichever of the view's menus offers it."""
    found = next(
        (
            c
            for c in items(view)
            if isinstance(_control(c), discord.ui.Select)
            and value in [o.value for o in _control(c).options]
        ),
        None,
    )
    assert found is not None, f"no menu on the view offers {value!r}"
    menu = _control(found)
    assert not menu.disabled, f"the menu offering {value!r} is disabled"
    interaction.data["values"] = [value]
    menu._refresh_state(interaction, interaction.data)  # as discord.py does
    await found.callback(interaction)


async def pick_many(view, values: list[str], interaction: "FakeInteraction") -> None:
    """Choose several values in the one menu offering the first of them."""
    menu = next(
        c
        for c in items(view)
        if isinstance(c, discord.ui.Select)
        and values[0] in [o.value for o in c.options]
    )
    interaction.data["values"] = values
    menu._refresh_state(interaction, interaction.data)
    await menu.callback(interaction)


def fill(modal, field: str, text: str) -> None:
    """Type `text` into a modal's text box, as the player would."""
    getattr(modal, field)._value = text  # discord.py keeps what was typed here


def tick(modal, field: str, on: bool = True) -> None:
    """Tick (or untick) a modal's checkbox."""
    getattr(modal, field)._value = on


def choose(modal, field: str, value: str) -> None:
    """Choose `value` in a modal's menu; it must be one of the menu's options."""
    menu = getattr(modal, field)
    assert value in [o.value for o in menu.options], f"{value!r} isn't offered"
    menu._values = [value]


def labels(modal) -> dict[str, str | None]:
    """Each of a modal's input headings, with the description under it."""
    return {
        item.text: item.description
        for item in modal.children
        if isinstance(item, discord.ui.Label)
    }


async def refused(cog, interaction: "FakeInteraction", call) -> dict:
    """Run a command the way discord.py does: an EconomyError it raises goes to
    the cog's error handler. Returns the private refusal it sent."""
    from butterbot.features.economy.errors import EconomyError

    try:
        await call
    except EconomyError as e:
        await cog.cog_app_command_error(interaction, e)
    [reply] = interaction.sent or interaction.followups
    assert reply["ephemeral"], "a refusal must be private"
    return reply


# ---------------- The database ----------------


async def set_stat(db, user_id: int, column: str, value) -> None:
    """Set one user_work_stats column, e.g. mining_level."""
    await db._create_user_if_not_exists(user_id)
    await db.connection.execute(
        f"UPDATE user_work_stats SET {column} = ? WHERE user_id = ?", (value, user_id)
    )
    await db.connection.commit()


async def ledger_sums(db, user_id: int) -> dict[str, int]:
    """What the money ledger recorded for each of the user's accounts."""
    async with db.connection.execute(
        "SELECT account, SUM(change) FROM money_ledger WHERE user_id = ? "
        "GROUP BY account",
        (user_id,),
    ) as cursor:
        return {account: total for account, total in await cursor.fetchall()}


async def open_bets(db) -> int:
    async with db.connection.execute("SELECT COUNT(*) FROM open_bets") as cursor:
        return (await cursor.fetchone())[0]


async def assert_books_balance(bot, *user_ids: int) -> None:
    """Each wallet and bank equals what the money ledger recorded for it, and no
    bet is left open: nothing was paid or taken without a ledger row."""
    repo = bot.economy.repo
    for user_id in user_ids:
        recorded = await ledger_sums(bot.database, user_id)
        held = {"wallet": await repo.wallet(user_id)}
        held["bank"] = (await repo.bank(user_id)).balance
        for account, balance in held.items():
            assert balance == recorded.get(account, 0), (
                f"{account} of {user_id} drifted"
            )
    assert await open_bets(bot.database) == 0, "a bet was left open"


def page_parts(page) -> dict[str, str]:
    """A layout.Page's labelled parts, in order: {label: its lines}. A block
    ("**Numbers**" over its lines) or a one-line part ("**🔥 Streaks** 2W")."""
    found = {}
    for item in page.body:
        content = getattr(item, "content", "")
        first, _, rest = content.partition("\n")
        if first.startswith("**") and first.endswith("**") and first.count("**") == 2:
            found[first.strip("*")] = rest
            continue
        for line in content.splitlines():
            if line.startswith("**") and (end := line.find("**", 2)) > 0:
                found[line[2:end]] = line[end + 2 :].lstrip()
    return found


def facts(embed) -> dict[str, str]:
    """An embed's one-line facts ("💰 Wallet • **$1,200**"): {label: value}."""
    found = {}
    for line in (embed.description or "").splitlines():
        label, sep, value = line.partition(" • ")
        if sep and not line.startswith("-#"):
            found[label] = value
    return found
