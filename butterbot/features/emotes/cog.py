"""/emote copy and the Copy emoji message menu (both ask moderators first),
and /emote delete. A request waits in emote_requests (decision 0016), so
Approve and Deny work after a restart and an unanswered one still expires."""

from datetime import timedelta
from io import BytesIO

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from butterbot.core import embeds, lasting
from butterbot.core.clock import utcnow
from butterbot.core.logger import setup_logger
from butterbot.core.lookup import LOOKUP_ERRORS, find_channel
from butterbot.core.replies import NO_PINGS, refuse
from butterbot.core.scheduling import keep_running, start_jobs
from butterbot.features.emotes import rules
from butterbot.features.emotes.repository import EmoteRequestRepository, Request
from butterbot.features.emotes.views import (
    APPROVE,
    ASK_KEY,
    REQUEST_TIMEOUT,
    CopyForm,
    DeleteEmojiView,
    EmojiChoice,
    added_card,
    delete_emoji,
    denied_card,
    expired_card,
    failed_card,
    request_post,
)

logger = setup_logger("Emotes")
ANSWERED = "Another moderator already answered this, or it expired."
USER_AGENT = (
    "Butterbot Discord bot (+https://github.com/BrianCheung1/butterbotrevamped)"
)


class Emotes(commands.Cog):
    group = app_commands.Group(
        name="emote", description="Copy and delete server emojis", guild_only=True
    )

    def __init__(self, bot) -> None:
        self.bot = bot
        self.requests = EmoteRequestRepository(bot.database)
        self.copy_menu = app_commands.ContextMenu(
            name="Copy emoji",
            callback=self.copy_emoji_menu,
            allowed_contexts=app_commands.AppCommandContext(guild=True),
        )

    async def cog_load(self) -> None:
        self.bot.tree.add_command(self.copy_menu)
        lasting.register(self.bot, ASK_KEY, self._answer, "")
        start_jobs(self.bot, self.expire_requests)

    async def cog_unload(self) -> None:
        self.bot.tree.remove_command(self.copy_menu.name, type=self.copy_menu.type)
        lasting.forget(ASK_KEY)
        self.expire_requests.cancel()

    async def _download(self, url: str) -> bytes:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(
            timeout=timeout, headers={"User-Agent": USER_AGENT}
        ) as session:
            async with session.get(url) as response:
                if response.status != 200:
                    raise rules.EmoteError("Couldn't download that image.")
                # Read a little past the limit so a huge file fails fast.
                data = await response.content.read(rules.MAX_BYTES * 8)
        return data

    @group.command(
        name="copy",
        description="Ask to add an emoji: pick or paste one, or leave it empty for a form.",
    )
    @app_commands.describe(
        emoji="A custom emoji or an image link; type a name to search your other "
        "servers",
        name="Its name here: letters, numbers and _ (empty keeps its own)",
    )
    async def steal_emote(
        self,
        interaction: discord.Interaction,
        emoji: str | None = None,
        name: str | None = None,
    ) -> None:
        """With an emoji, straight to the moderators; without, the form (for
        an upload or a link)."""
        if emoji:
            if not emoji.lstrip().lower().startswith(("<", "http")):  # a name was typed
                found = rules.by_name(self._known(interaction), emoji)
                if found is None:
                    await refuse(
                        interaction,
                        f"No single emoji called `{rules.clean_label(emoji)}` in your "
                        "other servers that Butterbot is in. Pick one from the suggestions as you "
                        "type, or paste the emoji or its link.",
                    )
                    return
                emoji = found.code
            await self._request(interaction, emoji, name, None)
            return
        if name:
            await refuse(
                interaction,
                "Pick the emoji in `emoji` too, or leave both empty to open the "
                "form (to upload an image).",
            )
            return
        await interaction.response.send_modal(CopyForm(self._request))

    @steal_emote.autocomplete("emoji")
    async def copy_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """Emojis from the bot's other servers, so copying one needs no Nitro."""
        return [
            app_commands.Choice(name=label, value=value)
            for label, value in rules.suggestions(self._known(interaction), current)
        ]

    def _known(self, interaction: discord.Interaction) -> list[rules.Known]:
        """Custom emojis from the bot's other servers that whoever asks is
        also in: never this one (those are already here), and never a server
        they aren't in, so its name and emojis stay private."""
        here = getattr(interaction.guild, "id", None)
        user_id = interaction.user.id
        return [
            rules.Known(e.name, e.id, e.animated, e.guild.name)
            for e in self.bot.emojis
            if e.guild_id != here
            and e.available
            and e.guild.get_member(user_id) is not None
        ]

    async def copy_emoji_menu(
        self, interaction: discord.Interaction, message: discord.Message
    ) -> None:
        """Right-click a message, Apps, Copy emoji: its custom emojis (in the
        text or its reactions), so nobody needs Nitro to paste one."""
        found = rules.emojis_in(
            message.content or "",
            [str(r.emoji) for r in message.reactions if getattr(r.emoji, "id", None)],
        )
        if not found:
            await refuse(
                interaction,
                "That message has no custom emoji. Right-click one with a custom "
                "emoji in its text or reactions, or use `/emote copy`.",
            )
            return
        if len(found) == 1:
            await self._request(interaction, found[0], None, None)
            return
        await EmojiChoice(interaction.user.id, found, self._request).open(
            interaction, ephemeral=True
        )

    async def _request(
        self,
        interaction: discord.Interaction,
        emote_or_url: str | None,
        name: str | None,
        attachment: discord.Attachment | None,
    ) -> None:
        """Download and check the image, then post it for a moderator."""
        await interaction.response.defer()
        try:
            source = rules.parse(
                emote_or_url,
                name,
                attachment.filename if attachment else None,
                attachment.url if attachment else None,
            )
            image = rules.prepare(source, await self._download(source.url))
        except rules.EmoteError as e:
            await refuse(interaction, str(e))
            return
        except (aiohttp.ClientError, TimeoutError, OSError) as e:
            logger.warning(f"Emote download failed: {e}")
            await refuse(interaction, "Couldn't download or read that image.")
            return
        expires = utcnow() + timedelta(seconds=REQUEST_TIMEOUT)
        filename = rules.image_filename(image)
        message = await interaction.followup.send(
            view=request_post(source.name, interaction.user.id, expires, filename),
            file=discord.File(BytesIO(image), filename=filename),
            wait=True,
        )
        saved = Request(
            message.id,
            interaction.channel_id,
            interaction.guild.id,
            interaction.user.id,
            source.name,
            expires,
        )
        try:
            await self.requests.add(saved)
        except Exception:  # a card with no request would answer no one
            logger.exception(f"Couldn't save emoji request {message.id}")
            try:
                await message.delete()
            except discord.HTTPException:
                pass
            await refuse(interaction, "Couldn't save your request. Try again.")

    # ---------------- Answering a request ----------------

    async def _answer(self, interaction: discord.Interaction, owner: int, state: str):
        """Approve or Deny, by anyone with Manage Emojis, once: the request is
        taken from emote_requests first, so two moderators can't both answer."""
        if not interaction.user.guild_permissions.manage_emojis_and_stickers:
            await refuse(interaction, "You need Manage Emojis to answer this.")
            return None
        saved = await self.requests.take(interaction.message.id)
        if saved is None:
            await refuse(interaction, ANSWERED)
            return None
        name, asker = saved.name, saved.requester_id
        if saved.expires <= utcnow():  # before the hourly check got to it
            await self._tell_expired(saved)
            return expired_card(name)
        if state != APPROVE:
            await self._tell(asker, embeds.failure(
                "Emoji denied", description=f"Your emoji `{name}` was denied."
            ))  # fmt: skip
            return denied_card(name, asker, interaction.user)
        try:
            image = await interaction.message.attachments[0].read()
            emoji = await interaction.guild.create_custom_emoji(
                name=name,
                image=image,
                reason=f"Approved by {interaction.user} for user {asker}",
            )
        # Every failure lands here: the request is already taken, so it must
        # end with an answer on the card and a DM, never stay half done.
        except Exception as e:
            if isinstance(e, discord.HTTPException):
                reason = f"Discord said: {e.text or e}"
            elif isinstance(e, IndexError):
                reason = "The request's image is gone."
            elif isinstance(e, ValueError):  # discord.py can't tell what it is
                reason = "That file isn't an image Discord can use."
            else:  # a dropped connection, a timeout
                reason = "Couldn't reach Discord. Ask again with `/emote copy`."
                logger.exception(f"[EMOTE] :{name}: not added")
            logger.info(f"[EMOTE] :{name}: not added: {e}")
            await self._tell(asker, embeds.failure(
                "Emoji not added",
                description=f"`{name}` was approved but Discord couldn't add it.",
            ))  # fmt: skip
            return failed_card(reason)
        logger.info(f"[EMOTE] {interaction.user.id} added :{name}: for {asker}")
        await self._tell(asker, embeds.success(
            "Emoji added", description=f"{emoji} `:{name}:` was added."
        ))  # fmt: skip
        return added_card(emoji, name, asker, interaction.user, interaction.guild)

    @tasks.loop(hours=1)
    @keep_running
    async def expire_requests(self) -> None:
        """Closes emoji requests nobody answered within a day and tells whoever
        asked."""
        for message_id in await self.requests.expired(utcnow()):
            saved = await self.requests.take(message_id)
            if saved is None:
                continue  # answered meanwhile
            try:
                channel = await find_channel(self.bot, saved.channel_id)
                await channel.get_partial_message(message_id).edit(
                    view=expired_card(saved.name), allowed_mentions=NO_PINGS
                )
            except LOOKUP_ERRORS as e:  # deleted, or the bot can't see it now
                logger.info(f"Emoji request {message_id} can't be closed: {e}")
            except Exception:  # taken already: still tell them, then go on
                logger.exception(f"Emoji request {message_id} can't be closed")
            await self._tell_expired(saved)

    @expire_requests.before_loop
    async def _before_expiring(self) -> None:
        await self.bot.wait_until_ready()

    async def _tell_expired(self, saved: Request) -> None:
        await self._tell(saved.requester_id, embeds.warning(
            "Emoji request expired",
            description=f"Nobody answered your request for `{saved.name}`.",
        ))  # fmt: skip

    async def _tell(self, user_id: int, embed: discord.Embed) -> None:
        """DM whoever asked; nothing if their DMs are closed or they're gone."""
        try:
            user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
            await user.send(embed=embed)
        except discord.HTTPException:
            pass

    async def emoji_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        return [
            app_commands.Choice(name=f"{emoji.name}", value=str(emoji.id))
            for emoji in interaction.guild.emojis
            if current.lower() in emoji.name.lower()
        ][:25]

    @group.command(
        name="delete",
        description="Delete an emoji from this server.",
        extras={"needs": "Manage Emojis"},  # checked in the command; shown in /help
    )
    @app_commands.describe(emote="The emoji to delete; leave empty to pick from a list")
    @app_commands.autocomplete(emote=emoji_autocomplete)
    async def delete_emote(
        self, interaction: discord.Interaction, emote: str | None = None
    ) -> None:
        if not interaction.user.guild_permissions.manage_emojis_and_stickers:
            await refuse(interaction, "You need Manage Emojis to delete emojis.")
            return
        if not emote:
            if not interaction.guild.emojis:
                await refuse(interaction, "This server has no emojis.")
                return
            view = DeleteEmojiView(interaction.user.id, list(interaction.guild.emojis))
            await view.open(interaction)
            return
        emoji = None
        if emote.isdigit():
            emoji = discord.utils.get(interaction.guild.emojis, id=int(emote))
        if emoji is None:
            emoji = discord.utils.get(interaction.guild.emojis, name=emote.strip(":"))
        if emoji is None:
            await refuse(interaction, "That emoji isn't in this server.")
            return
        await interaction.response.defer()  # reading the image takes a moment
        try:
            embed, image = await delete_emoji(emoji, interaction.user)
        except discord.HTTPException as e:
            await refuse(interaction, f"Couldn't delete it: {e.text or e}")
            return
        if image:
            await interaction.followup.send(embed=embed, file=image)
        else:
            await interaction.followup.send(embed=embed)


async def setup(bot) -> None:
    await bot.add_cog(Emotes(bot))
