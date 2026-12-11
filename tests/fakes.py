"""Stand-ins for Discord objects that record what the bot did with them.

    i = FakeInteraction(FakeUser(7))
    await view.some_button.callback(i)
    assert i.edits[-1]["embed"].title == "..."

Each list holds the keyword arguments of one call, oldest first.
"""

from types import SimpleNamespace

import discord


class FakeUser:
    def __init__(self, user_id: int = 1, name: str = "Tester") -> None:
        self.id = user_id
        self.name = self.display_name = name
        self.mention = f"<@{user_id}>"
        self.accent_color = None
        self.bot = False
        self.display_avatar = SimpleNamespace(url="https://example.com/a.png")


class FakeMessage:
    def __init__(self, message_id: int = 1) -> None:
        self.id = message_id
        self.edits: list[dict] = []
        self.deleted = False
        self.flags = SimpleNamespace(loading=False)

    async def edit(self, **kwargs) -> None:
        self.edits.append(kwargs)

    async def delete(self) -> None:
        self.deleted = True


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
        self.sent: list[dict] = []  # response.send_message
        self.edits: list[dict] = []  # response.edit_message
        self.followups: list[dict] = []  # followup.send
        self.original_edits: list[dict] = []  # edit_original_response
        self.modals: list = []
        self.deferred = False
        self.original_deleted = False
        self.response = FakeResponse(self)
        self.followup = SimpleNamespace(send=self._followup)

    async def _followup(self, content=None, **kwargs) -> None:
        self.followups.append({"content": content, **kwargs} if content else kwargs)

    async def edit_original_response(self, **kwargs) -> None:
        self.original_edits.append(kwargs)

    async def delete_original_response(self) -> None:
        self.original_deleted = True

    async def original_response(self) -> FakeMessage:
        FakeInteraction.next_message_id += 1
        message = FakeMessage(FakeInteraction.next_message_id)
        thinking = discord.InteractionResponseType.deferred_channel_message
        message.flags.loading = self.response.type is thinking and not self.followups
        return message
