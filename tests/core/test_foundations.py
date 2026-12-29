"""The shared building blocks: OwnedView, keep_running, Notice and refuse."""

import discord
from discord.ext import tasks

from butterbot.core.embeds import Color
from butterbot.core.notice import Notice
from butterbot.core.replies import NO_PINGS
from butterbot.core.scheduling import keep_running
from butterbot.core.views import OwnedView
from butterbot.features.economy.errors import EconomyError
from butterbot.features.economy.hints import refuse_economy_error as refuse
from butterbot.features.economy.repository import EconomyRepository
from tests.fakes import FakeInteraction, FakeMessage, FakeUser


class Panel(OwnedView):
    @discord.ui.button(label="Go")
    async def go(self, interaction, button) -> None:
        pass


# ---------------- OwnedView ----------------


async def test_only_the_owner_can_press():
    view = Panel(1, hint="Run `/bank` to open your own.")
    assert await view.interaction_check(FakeInteraction(FakeUser(1)))

    stranger = FakeInteraction(FakeUser(2))
    assert not await view.interaction_check(stranger)
    [reply] = stranger.sent
    assert reply["ephemeral"]
    assert (
        reply["embed"].description
        == "These buttons aren't yours. Run `/bank` to open your own."
    )


async def test_a_view_without_an_owner_is_for_everyone():
    assert await Panel(None).interaction_check(FakeInteraction(FakeUser(2)))


async def test_timeout_greys_out_buttons_but_keeps_links():
    view = Panel(1)
    view.add_item(discord.ui.Button(label="Site", url="https://example.com"))
    view.message = FakeMessage()
    await view.on_timeout()
    [edit] = view.message.edits
    assert edit["view"] is view
    assert view.go.disabled and not view.children[-1].disabled


async def test_timeout_can_remove_the_buttons():
    class Gone(Panel):
        remove_on_timeout = True

    view = Gone(1)
    view.message = FakeMessage()
    await view.close(content=None)
    assert view.message.edits == [
        {"view": None, "allowed_mentions": NO_PINGS, "content": None}
    ]


async def test_timeout_edits_a_private_reply_through_its_interaction():
    origin = FakeInteraction()
    view = Panel(1, origin=origin)
    await view.on_timeout()
    assert origin.original_edits == [{"view": view, "allowed_mentions": NO_PINGS}]


async def test_timeout_survives_a_deleted_message():
    class Deleted(FakeMessage):
        async def edit(self, **kwargs):
            raise discord.NotFound(_response(404), "gone")

    view = Panel(1)
    view.message = Deleted()
    await view.on_timeout()  # no error


def _response(status):
    from types import SimpleNamespace

    return SimpleNamespace(status=status, reason="x")


# ---------------- keep_running ----------------


async def test_a_failing_job_is_logged_and_the_loop_keeps_going(caplog):
    runs = []

    @keep_running
    async def job(n):
        runs.append(n)
        raise ValueError("bad night")

    await job(1)
    await job(2)  # still runs
    assert runs == [1, 2]
    assert "Scheduled job" in caplog.text and "bad night" in caplog.text


async def test_keep_running_works_under_tasks_loop():
    class Cog:
        @tasks.loop(hours=1)
        @keep_running
        async def nightly(self):
            raise RuntimeError

    cog = Cog()
    await cog.nightly.coro(cog)  # raises nothing
    assert cog.nightly.coro.__name__ == "nightly"


# ---------------- Notice ----------------


def test_notices_know_how_they_went():
    ok, bad, info = Notice.success("Done."), Notice.failure("No."), Notice.info("🎫 Hi")
    assert (ok.text, bad.text, info.text) == ("✅ Done.", "❌ No.", "🎫 Hi")
    assert ok.succeeded and not ok.failed and bad.failed and not info.succeeded
    assert (ok.color, bad.color, info.color) == (
        Color.SUCCESS,
        Color.FAILURE,
        Color.INFO,
    )
    assert str(ok) == "✅ Done."


# ---------------- refuse ----------------


async def test_refuse_answers_economy_errors_privately(db):
    economy = EconomyRepository(db)
    i = FakeInteraction()
    assert await refuse(economy, i, EconomyError("Not now."))
    [reply] = i.sent
    assert reply["ephemeral"] and reply["embed"].description == "Not now."
    assert i.extras["error_handled"]


async def test_refuse_after_thinking_is_still_private(db):
    economy = EconomyRepository(db)
    i = FakeInteraction()
    await i.response.defer()
    wrapped = discord.app_commands.CommandInvokeError.__new__(
        discord.app_commands.CommandInvokeError
    )
    wrapped.original = EconomyError("Not now.")
    assert await refuse(economy, i, wrapped)
    assert i.original_deleted  # the public "thinking..." goes
    [reply] = i.followups
    assert reply["ephemeral"] and reply["embed"].description == "Not now."


async def test_refusal_after_a_button_keeps_the_panel():
    from butterbot.core.replies import refuse as refuse_text

    i = FakeInteraction()
    await i.response.defer(update=True)
    await refuse_text(i, "Not now.")
    assert not i.original_deleted
    [reply] = i.followups
    assert reply["ephemeral"]


async def test_refuse_leaves_other_errors_alone(db):
    i = FakeInteraction()
    assert not await refuse(EconomyRepository(db), i, ValueError("boom"))
    assert i.sent == [] and "error_handled" not in i.extras


def test_stored_times_read_in_both_formats():
    from datetime import UTC, datetime

    from butterbot.core.clock import parse_stored_time, to_db_time

    moment = datetime(2026, 1, 1, 12, 30, tzinfo=UTC)
    assert parse_stored_time(to_db_time(moment)) == moment  # the DB format
    assert parse_stored_time(moment.isoformat()) == moment  # older ISO rows
    assert parse_stored_time("2026-01-01T12:30:00") == moment  # no zone: UTC


async def test_refusal_after_an_answer_keeps_the_answer():
    from butterbot.core.replies import refuse as refuse_text

    i = FakeInteraction()
    await i.response.defer()
    await i.followup.send(embed=discord.Embed(title="Your result"))
    await refuse_text(i, "Not now.", "Too slow")
    assert not i.original_deleted
    assert i.followups[-1]["ephemeral"]
    assert i.followups[-1]["embed"].title.endswith("Too slow")


def test_a_backfill_estimates_when_it_finishes():
    from datetime import UTC, datetime, timedelta

    from butterbot.core.scheduling import finish_by

    now = datetime(2026, 12, 25, tzinfo=UTC)
    every = timedelta(minutes=5)
    assert finish_by(4786, 20, every, now) == now + 240 * every  # 239.3 runs
    assert finish_by(20, 20, every, now) == now + every
    assert finish_by(1, 20, every, now) == now + every
