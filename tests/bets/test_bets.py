"""/bet end to end: the form, stakes from the card,
the opener's (or a mod's) result, forgotten bets given back, and the money
books after each."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from butterbot.core import background
from butterbot.core.replies import NO_PINGS
from butterbot.features.bets import rules, views
from butterbot.features.bets.cog import Bets
from butterbot.features.bets.rules import Status
from tests.fakes import (
    FakeBot,
    FakeChannel,
    FakeInteraction,
    FakeMessage,
    FakeUser,
    assert_books_balance,
    fill,
    http_error,
    items,
    layout_text,
    press,
)

T0 = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)
MIN = timedelta(minutes=1)
MOD, A, B, C = FakeUser(1, "Mod"), FakeUser(2, "A"), FakeUser(3, "B"), FakeUser(4, "C")
OPENER = FakeUser(5, "Opener")  # not a mod: anyone can open a bet
SERVER_MOD = FakeUser(6, "ServerMod")  # a mod here, but not the bot owner (MOD)
WIN, LOSE = "0", "1"  # the answers' keys in open_bet's Win / Lose bet


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
async def bot(db):
    bot = FakeBot(db)
    for user in (MOD, A, B, C, OPENER, SERVER_MOD):
        await bot.economy.repo.set_wallet(user.id, 10_000)
    bot.channel = FakeChannel(7)
    bot.channel.guild = SimpleNamespace(
        id=5, name="Server", get_member=lambda user_id: (
            SimpleNamespace(guild_permissions=SimpleNamespace(moderate_members=True))
            if user_id == SERVER_MOD.id else None
        ),
        get_channel_or_thread=lambda channel_id: bot.channel,
    )  # fmt: skip
    bot.channel.permissions_for = lambda member: SimpleNamespace(view_channel=True)
    bot.get_channel = lambda channel_id: bot.channel
    bot.bets.clock = Clock()
    return bot


@pytest.fixture
async def cog(bot):
    cog = Bets(bot)
    await cog.cog_load()
    yield cog
    await cog.cog_unload()


def interaction(bot, user) -> FakeInteraction:
    i = FakeInteraction(user, bot.channel)
    i.client = bot
    i.message = FakeMessage()
    return i


async def open_bet(cog, bot, minutes="", by=MOD):
    """A Win / Lose bet; returns the bet and its card."""
    opened = await open_question(cog, bot, "Will we win?", "Win\nLose", by, minutes)
    card = opened.sent[0]["view"]
    bet = (await bot.bets.repo.waiting())[-1]
    return bet, card


async def open_question(cog, bot, question, answers=None, by=OPENER, minutes=""):
    """A bet through the form; answers None keeps the form's Yes / No."""
    await cog.start.callback(cog, i := interaction(bot, by))
    [form] = i.modals
    fill(form, "question", question)
    if answers is not None:
        fill(form, "answers", answers)
    fill(form, "minutes", minutes)
    await form.on_submit(submitted := interaction(bot, by))
    return submitted


async def stake(cog, bot, card, user, label, amount):
    await press(card, label, click := interaction(bot, user))
    if not click.modals:  # refused at the click, before the form
        return click
    [form] = click.modals
    fill(form, "amount", amount)
    submitted = interaction(bot, user)
    bet = await bot.bets.repo.get(card_bet_id(card))
    submitted.message = FakeMessage(bet.message_id)  # the card the form is from
    await form.on_submit(submitted)
    return submitted


def card_bet_id(card) -> int:
    for c in items(card):
        custom_id = getattr(getattr(c, "item", c), "custom_id", None) or ""
        if custom_id.startswith("bet:"):
            return int(custom_id.split(":")[1])
    raise AssertionError("no bet button on this card")


async def tools_for(cog, bot, card, user=MOD):
    """The Manage bet panel."""
    await press(card, "Manage bet", click := interaction(bot, user))
    return click.sent[0]["view"]


async def pick(cog, bot, answer, user=MOD, confirm=True):
    """Pick winner on the card as it's drawn now (it shows once betting has
    ended), then `answer`, then Confirm; returns the private panel."""
    bet = (await bot.bets.repo.waiting())[-1]
    card = views.post(bet, await bot.bets.repo.stakes(bet.id), bot.bets.clock())
    await press(card, "Pick winner", click := interaction(bot, user))
    panel = click.sent[0]["view"]
    await press(panel, answer, interaction(bot, user))
    if confirm:
        await press(panel, "Confirm", interaction(bot, user))
    return panel


def labels(view) -> dict[str, bool]:
    """Each button's label: whether it's greyed out."""
    found = {}
    for c in items(view):
        button = getattr(c, "item", c)
        if getattr(button, "label", None):
            found[button.label] = button.disabled
    return found


async def card_now(bot, bet_id: int = 1):
    """The bet's card as it is now: its last edit, or as it was sent again
    when betting closed (a FakeChannel message's id is its place in sent)."""
    bet = await bot.bets.repo.get(bet_id)
    message = bot.channel.messages.get(bet.message_id)
    if message is not None and message.edits:
        return message.edits[-1]["view"]
    return bot.channel.sent[bet.message_id - 1]["view"]


async def shown(bot, bet_id: int = 1) -> str:
    return layout_text(await card_now(bot, bet_id))


# ---------------- Opening ----------------


async def test_anyone_opens_a_bet_with_their_own_answers(cog, bot):
    opened = await open_question(
        cog, bot, "Who tops the scoreboard?", "Atomic\n\nJett\nsage\nJETT\n"
    )
    card = opened.sent[0]["view"]
    text = layout_text(card)
    assert "**Who tops the scoreboard?**" in text and "Opened by <@5>" in text
    assert list(labels(card)) == ["Atomic", "Jett", "sage", "Manage bet"]
    bet = (await bot.bets.repo.waiting())[0]
    assert bet.sides == {"0": "Atomic", "1": "Jett", "2": "sage"}
    assert bet.message_id is not None

    await stake(cog, bot, card, A, "Jett", "1000")
    await stake(cog, bot, card, B, "Atomic", "2000")
    await stake(cog, bot, card, C, "sage", "1000")
    tools = await tools_for(cog, bot, card, OPENER)  # the opener runs it
    await press(tools, "End betting now", interaction(bot, OPENER))
    asked = await pick(cog, bot, "Jett", OPENER, confirm=False)
    assert (
        "Pay out **Jett**? 1 person on it shares the $3,000 bet on the other "
        "answers, and gets their own stake back."
    ) in layout_text(asked)
    assert await bot.wallet(A.id) == 9_000  # nothing paid before Confirm
    await press(asked, "Confirm", interaction(bot, OPENER))
    assert await bot.wallet(A.id) == 9_000 + 4_000
    assert "✅ **Jett** • Settled by Opener" in await shown(bot)
    assert "1 winner shared the $3,000 bet on the other answers: <@2> +$3,000" in (
        await shown(bot)
    )
    await assert_books_balance(bot, A.id, B.id, C.id, OPENER.id)


async def test_the_opener_may_bet_and_then_a_mod_settles_it(cog, bot):
    opened = await open_question(cog, bot, "Who wins?", "Yes\nNo")
    card = opened.sent[0]["view"]
    await stake(cog, bot, card, OPENER, "Yes", "1000")
    await stake(cog, bot, card, A, "No", "1000")
    assert len(await bot.bets.repo.stakes(1)) == 2  # the opener's stake counts
    await press(card, "Manage bet", click := interaction(bot, OPENER))
    assert "a mod with no money on it" in click.sent[0]["embed"].description
    tools = await tools_for(cog, bot, card, SERVER_MOD)
    await press(tools, "End betting now", interaction(bot, SERVER_MOD))
    assert "Waiting for a mod with no money on it" in await shown(bot)
    await pick(cog, bot, "Yes", SERVER_MOD)
    assert "✅ **Yes**" in await shown(bot)
    await assert_books_balance(bot, OPENER.id, A.id)


async def test_the_card_is_sent_again_when_the_result_is_in(cog, bot):
    opened = await open_question(cog, bot, "Who wins?", "Yes\nNo")
    card = opened.sent[0]["view"]
    await stake(cog, bot, card, A, "Yes", "1000")
    await stake(cog, bot, card, B, "No", "1000")
    tools = await tools_for(cog, bot, card, MOD)
    await press(tools, "End betting now", interaction(bot, MOD))
    closed_card = (await bot.bets.repo.get(1)).message_id
    await pick(cog, bot, "Yes", MOD)
    bet = await bot.bets.repo.get(1)
    assert bet.message_id != closed_card  # a new message at the bottom
    assert bot.channel.messages[closed_card].deleted
    last = bot.channel.sent[-1]
    assert "Bet settled" in layout_text(last["view"])
    assert last["allowed_mentions"] is NO_PINGS


async def test_a_bet_needs_two_to_five_answers(cog, bot):
    one = await open_question(cog, bot, "Rain?", "Yes")
    assert one.sent[0]["ephemeral"] and "2 to 5" in one.sent[0]["embed"].description
    six = await open_question(cog, bot, "Pick", "\n".join("abcdef"))
    assert six.sent[0]["ephemeral"]
    assert await bot.bets.repo.waiting() == []


async def test_a_question_is_shown_as_written_not_as_markdown(cog, bot):
    opened = await open_question(cog, bot, "@everyone **free** money?", "Yes\nNo")
    text = layout_text(opened.sent[0]["view"])
    assert "@everyone" not in text and "\\*\\*free\\*\\*" in text


async def test_someone_else_cant_use_the_tools(cog, bot):
    opened = await open_question(cog, bot, "Rain?", "Yes\nNo")
    card = opened.sent[0]["view"]
    await press(card, "Manage bet", click := interaction(bot, C))
    assert "Only whoever opened" in click.sent[0]["embed"].description


async def test_one_person_can_only_have_a_few_bets_waiting(cog, bot):
    for _ in range(rules.PER_PERSON):
        await open_question(cog, bot, "Rain?", "Yes\nNo")
    await refused_open(cog, bot, OPENER)


async def refused_open(cog, bot, user):
    from butterbot.features.bets.service import TooManyOfYours

    with pytest.raises(TooManyOfYours):
        await cog.start.callback(cog, interaction(bot, user))


async def test_the_form_starts_with_yes_no_and_five_minutes(cog, bot):
    opened = await open_question(cog, bot, "Rain?")
    card = opened.sent[0]["view"]
    assert list(labels(card)) == ["Yes", "No", "Manage bet"]
    bet = (await bot.bets.repo.waiting())[0]
    assert bet.closes_at == T0 + rules.WINDOW * MIN


async def test_the_opener_picks_how_long_betting_stays_open(cog, bot):
    bet, card = await open_bet(cog, bot, minutes="30")
    assert bet.closes_at == T0 + 30 * MIN
    assert list(labels(card)) == ["Win", "Lose", "Manage bet"]
    placed = await stake(cog, bot, card, A, "Win", "1k")
    redrawn = layout_text(placed.edits[0]["view"])
    assert "$1,000" in redrawn and "nobody against it yet" in redrawn
    other = await stake(cog, bot, card, B, "Lose", "3000")
    redrawn = layout_text(other.edits[0]["view"])
    assert "wins **3x**" in redrawn and "wins **0.3x**" in redrawn
    tiny = views.wins_text(0.0, 100_000, 100_050)
    assert tiny == "wins **under 0.1x**"
    assert placed.followups[0]["ephemeral"]
    assert await bot.wallet(A.id) == 9_000
    await assert_books_balance(bot, A.id, B.id)


async def test_minutes_out_of_range_are_refused(cog, bot):
    for typed in ("1", "61", "soon"):
        refused = await open_question(cog, bot, "Rain?", minutes=typed)
        assert refused.sent[0]["ephemeral"]
    assert await bot.bets.repo.waiting() == []


async def test_you_can_add_to_your_side_but_not_switch(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Win", "100")
    await press(card, "Win", again := interaction(bot, A))
    [form] = again.modals  # says what they already have
    assert form.title == "Add to Win"
    assert form.children[0].description == "You have $100 on Win • Wallet: $9,900"
    await stake(cog, bot, card, A, "Win", "100")
    switched = await stake(cog, bot, card, A, "Lose", "100")
    assert not switched.modals  # refused at the click, before typing an amount
    [refusal] = switched.sent
    assert (
        refusal["ephemeral"]
        and "already bet on **Win**" in refusal["embed"].description
    )
    assert await bot.wallet(A.id) == 9_800


# ---------------- Results ----------------


async def test_closing_betting_takes_the_answers_off_the_card(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Win", "1000")
    await stake(cog, bot, card, B, "Lose", "3000")
    tools = await tools_for(cog, bot, card)
    assert not labels(tools)["End betting now"]
    await press(tools, "End betting now", interaction(bot, MOD))
    assert "Betting ended" in layout_text(tools)
    assert labels(tools)["End betting now"]  # greyed: it has ended
    text = await shown(bot)
    assert "Betting closed" in text and "Pick winner" in text
    assert list(labels(await card_now(bot))) == ["Pick winner", "Manage bet"]
    picker = await pick(cog, bot, "Lose")
    assert "Settled: **Lose**" in layout_text(picker)
    assert "Bet settled" in await shown(bot)
    assert await bot.wallet(B.id) == 7_000 + 4_000
    bet = await bot.bets.repo.get(1)
    assert bet.status == Status.SETTLED and bet.note == "Settled by Mod"
    await assert_books_balance(bot, A.id, B.id)


async def test_a_one_sided_bet_says_why_it_was_given_back(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Win", "1000")
    bot.bets.clock.now = T0 + 6 * MIN
    picker = await pick(cog, bot, "Win")
    bet = await bot.bets.repo.get(1)
    assert bet.status == Status.REFUNDED and bet.winner == WIN
    assert bet.note == "No one bet against it • Settled by Mod"
    assert "Every stake was given back: No one bet against it" in layout_text(picker)
    assert await bot.wallet(A.id) == 10_000
    await assert_books_balance(bot, A.id)


async def test_a_forgotten_bet_is_given_back(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Win", "1000")
    bot.bets.clock.now = T0 + 6 * MIN
    await cog.settle_bets.coro(cog)
    assert (await bot.bets.repo.get(1)).status == Status.OPEN
    bot.bets.clock.now = T0 + 5 * MIN + rules.GIVE_BACK_AFTER
    await cog.settle_bets.coro(cog)
    bet = await bot.bets.repo.get(1)
    assert (
        bet.status == Status.REFUNDED and bet.note == "No one posted a result in time"
    )
    assert await bot.wallet(A.id) == 10_000
    await assert_books_balance(bot, A.id)


async def test_betting_closes_on_time(cog, bot):
    _, card = await open_bet(cog, bot, minutes="2")
    bot.bets.clock.now = T0 + 3 * MIN
    await press(card, "Win", click := interaction(bot, A))
    assert click.sent[0]["ephemeral"] and click.modals == []


async def test_a_mod_can_give_it_all_back(cog, bot):
    opened = await open_question(cog, bot, "Rain?", "Yes\nNo")
    card = opened.sent[0]["view"]
    await stake(cog, bot, card, A, "Yes", "1000")
    await stake(cog, bot, card, B, "No", "1000")
    tools = await tools_for(cog, bot, card, MOD)
    await press(tools, "Cancel bet", interaction(bot, MOD))
    assert await bot.wallet(A.id) == await bot.wallet(B.id) == 10_000
    bet = await bot.bets.repo.get(1)
    assert bet.status == Status.REFUNDED and bet.note == "Cancelled by Mod"
    assert all(labels(tools).values())
    await assert_books_balance(bot, A.id, B.id)


async def test_a_bet_is_paid_once(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Win", "1000")
    await stake(cog, bot, card, B, "Lose", "1000")
    assert await bot.bets.settle(1, WIN, "Mod") is None  # still taking stakes
    bot.bets.clock.now = T0 + 6 * MIN
    assert await bot.bets.settle(1, "nonsense", "Mod") is None
    assert await bot.bets.settle(1, WIN, "Mod")
    assert await bot.bets.settle(1, LOSE, "Mod") is None
    assert await bot.bets.cancel(1, "Mod") is None
    assert await bot.wallet(A.id) == 11_000
    await assert_books_balance(bot, A.id, B.id)


async def test_a_server_can_have_only_a_few_bets_waiting(cog, bot):
    from butterbot.features.bets.service import TooManyBets

    for n in range(rules.OPEN_LIMIT):
        await bot.bets.open(
            5, 7, 100 + n, question="Rain?", answers={"0": "a", "1": "b"}
        )
    with pytest.raises(TooManyBets):
        await bot.bets.open(
            5, 7, MOD.id, question="Rain?", answers={"0": "a", "1": "b"}
        )


async def test_someone_with_money_on_it_cant_settle_it(cog, bot):
    _, card = await open_bet(cog, bot, by=OPENER)
    await stake(cog, bot, card, B, "Lose", "1000")
    tools = await tools_for(cog, bot, card, SERVER_MOD)  # no stake yet: it opens
    await stake(cog, bot, card, SERVER_MOD, "Win", "1000")
    await press(tools, "End betting now", click := interaction(bot, SERVER_MOD))
    assert "money on this bet" in click.sent[0]["embed"].description
    assert (await bot.bets.repo.get(1)).taking(bot.bets.clock.now)
    await press(card, "Manage bet", again := interaction(bot, SERVER_MOD))
    assert "money on this bet" in again.sent[0]["embed"].description


async def test_the_bot_owner_settles_a_bet_even_with_money_on_it(cog, bot):
    """Only the owner: a server mod with a stake still can't (above)."""
    _, card = await open_bet(cog, bot, by=OPENER)
    await stake(cog, bot, card, MOD, "Win", "1000")  # MOD is the bot owner
    await stake(cog, bot, card, B, "Lose", "1000")
    tools = await tools_for(cog, bot, card, MOD)
    await press(tools, "End betting now", interaction(bot, MOD))
    await pick(cog, bot, "Win", MOD)
    assert "✅ **Win**" in await shown(bot)
    assert await bot.wallet(MOD.id) == 10_000 + 1_000
    await assert_books_balance(bot, MOD.id, B.id, OPENER.id)


async def test_an_empty_wallet_is_told_how_to_get_money(cog, bot):
    _, card = await open_bet(cog, bot)
    await bot.economy.repo.set_wallet(A.id, 0)
    await press(card, "Win", click := interaction(bot, A))
    assert click.modals == [] and click.sent[0]["ephemeral"]
    said = click.sent[0]["embed"].description
    assert "wallet is empty" in said and "/daily" in said


async def test_the_amount_form_shows_the_wallet(cog, bot):
    _, card = await open_bet(cog, bot)
    await press(card, "Win", click := interaction(bot, A))
    [form] = click.modals
    assert "$10,000" in form.children[0].description


async def test_a_result_waits_for_betting_to_end(cog, bot):
    _, card = await open_bet(cog, bot)
    bet = await bot.bets.repo.get(1)
    stale = views.post(bet, [], bot.bets.clock.now + 6 * MIN)  # drawn as ended
    await press(stale, "Pick winner", click := interaction(bot, MOD))
    assert "still open" in click.sent[0]["embed"].description


async def test_back_pays_nothing(cog, bot):
    _, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Win", "1000")
    await stake(cog, bot, card, B, "Lose", "1000")
    bot.bets.clock.now = T0 + 6 * MIN
    asked = await pick(cog, bot, "Win", confirm=False)
    await press(asked, "Back", interaction(bot, MOD))
    assert "Which answer won?" in layout_text(asked)
    assert (await bot.bets.repo.get(1)).status == Status.OPEN
    assert await bot.wallet(A.id) == 9_000


async def test_only_the_opener_or_a_mod_picks_the_result(cog, bot):
    bet, _ = await open_bet(cog, bot, by=OPENER)
    bot.bets.clock.now = T0 + 6 * MIN
    card = views.post(bet, [], bot.bets.clock.now)
    await press(card, "Pick winner", click := interaction(bot, C))
    assert "Only whoever opened" in click.sent[0]["embed"].description


async def test_a_new_private_panel_replaces_the_last(cog, bot):
    """Manage bet and a result's Confirm share one panel; each stake's "Bet
    placed" replaces the one before."""
    _, card = await open_bet(cog, bot)
    first = await stake(cog, bot, card, A, "Win", "100")
    second = await stake(cog, bot, card, A, "Win", "100")
    assert first.followup_messages[0].deleted
    assert not second.followup_messages[0].deleted

    await press(card, "Manage bet", managed := interaction(bot, MOD))
    bot.bets.clock.now = T0 + 6 * MIN
    await pick(cog, bot, "Win", confirm=False)
    assert (await managed.original_response()).deleted


async def test_the_card_is_sent_again_when_betting_closes(cog, bot):
    """Once, at the bottom of the chat, and the old card is deleted."""
    bet, card = await open_bet(cog, bot)
    first = bet_message = (await bot.bets.repo.get(1)).message_id
    await cog.settle_bets()  # still taking stakes: nothing happens
    assert bot.channel.sent == []
    bot.bets.clock.now = T0 + 6 * MIN
    await cog.settle_bets()
    [again] = bot.channel.sent
    assert "Betting closed" in layout_text(again["view"])
    bet = await bot.bets.repo.get(1)
    assert bet.reposted and bet.message_id != bet_message
    assert bot.channel.messages[first].deleted
    await cog.settle_bets()  # only once
    assert len(bot.channel.sent) == 1


async def test_ending_betting_early_sends_the_card_again(cog, bot):
    _, card = await open_bet(cog, bot)
    tools = await tools_for(cog, bot, card)
    await press(tools, "End betting now", interaction(bot, MOD))
    assert len(bot.channel.sent) == 1 and (await bot.bets.repo.get(1)).reposted


# ---------------- Sticky cards ----------------


def said(user_id: int = A.id, channel_id: int = 7, from_command: bool = False):
    """A chat message on_message sees."""
    return SimpleNamespace(
        author=SimpleNamespace(id=user_id),
        channel=SimpleNamespace(id=channel_id),
        interaction_metadata=object() if from_command else None,
    )


async def chat(cog, *messages) -> None:
    for message in messages:
        await cog.on_message(message)
    await asyncio.gather(*list(background._running))


@pytest.fixture
def no_gap(monkeypatch):
    monkeypatch.setattr(rules, "STICKY_GAP", 0)


async def test_a_card_taking_stakes_follows_the_chat_down(cog, bot, no_gap):
    bet, card = await open_bet(cog, bot)
    first = bet.message_id
    await chat(cog, *[said()] * (rules.STICKY_AFTER - 1))
    assert (await bot.bets.repo.get(bet.id)).message_id == first  # not yet
    await chat(cog, said())
    moved = await bot.bets.repo.get(bet.id)
    assert moved.message_id != first and bot.channel.messages[first].deleted
    assert not moved.reposted  # betting hasn't closed: that move still comes
    assert bot.channel.sent[-1]["allowed_mentions"] is NO_PINGS
    assert "Bet started" in layout_text(bot.channel.sent[-1]["view"])


async def test_what_counts_as_chat_under_a_card(cog, bot, no_gap):
    bet, _ = await open_bet(cog, bot)
    first = bet.message_id
    bot_post = said(bot.user.id)  # the bot's own posts, like a card sent again
    elsewhere = said(channel_id=8)
    await chat(cog, *[bot_post] * 5, *[elsewhere] * 5)
    assert (await bot.bets.repo.get(bet.id)).message_id == first
    await chat(cog, *[said(bot.user.id, from_command=True)] * rules.STICKY_AFTER)
    assert (await bot.bets.repo.get(bet.id)).message_id != first  # /mine replies


async def test_a_card_waiting_for_its_result_follows_the_chat_too(cog, bot, no_gap):
    bet, card = await open_bet(cog, bot)
    tools = await tools_for(cog, bot, card, MOD)
    await press(tools, "End betting now", interaction(bot, MOD))
    closed = (await bot.bets.repo.get(bet.id)).message_id
    await chat(cog, *[said()] * rules.STICKY_AFTER)
    moved = await bot.bets.repo.get(bet.id)
    assert moved.message_id != closed and moved.reposted
    assert "Betting closed" in layout_text(bot.channel.sent[-1]["view"])
    await pick(cog, bot, "Win", MOD)  # ended: the card stays put now
    settled = (await bot.bets.repo.get(bet.id)).message_id
    await chat(cog, *[said()] * (rules.STICKY_AFTER * 2))
    assert (await bot.bets.repo.get(bet.id)).message_id == settled
    assert not cog._sticky


async def test_a_stake_from_a_moved_card_draws_the_card_now(cog, bot, no_gap):
    bet, card = await open_bet(cog, bot)
    await press(card, "Win", click := interaction(bot, A))  # the form opens
    await chat(cog, *[said()] * rules.STICKY_AFTER)  # the card moves meanwhile
    [form] = click.modals
    fill(form, "amount", "1000")
    submitted = interaction(bot, A)
    submitted.message = FakeMessage(bet.message_id)  # the old card
    await form.on_submit(submitted)
    assert "$1,000" in await shown(bot, bet.id)
    await assert_books_balance(bot, A.id)


async def test_a_card_that_cant_be_sent_again_waits_for_more_chat(cog, bot, no_gap):
    bet, _ = await open_bet(cog, bot)
    sends = []
    real = bot.channel.send

    async def refused(**kwargs):
        sends.append(kwargs)
        raise http_error("Missing Permissions")

    bot.channel.send = refused
    await chat(cog, *[said()] * rules.STICKY_AFTER, said(), said())
    assert len(sends) == 1  # not one try per message after the fifth
    bot.channel.send = real
    await chat(cog, *[said()] * rules.STICKY_AFTER)
    assert (await bot.bets.repo.get(bet.id)).message_id != bet.message_id


# ---------------- Who's on each answer ----------------


def test_bettors_are_added_up_per_person_biggest_first():
    at = T0
    stakes = [
        rules.Stake(1, "0", 500, at), rules.Stake(2, "0", 2000, at),
        rules.Stake(1, "0", 1000, at), rules.Stake(3, "1", 50, at),
    ]  # fmt: skip
    assert rules.bettors(stakes, "0") == [(2, 2000), (1, 1500)]
    assert rules.bettors(stakes, "1") == [(3, 50)]


async def test_the_card_lists_who_bet_on_each_answer(cog, bot, monkeypatch):
    bet, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Win", "1000")
    await stake(cog, bot, card, B, "Win", "3000")
    placed = await stake(cog, bot, card, C, "Lose", "500")
    text = layout_text(placed.edits[0]["view"])  # the card, redrawn
    assert f"-# <@{B.id}> $3K • <@{A.id}> $1K" in text
    assert f"-# <@{C.id}> $500" in text
    monkeypatch.setattr(views, "SHOWN_BETTORS", 1)
    text = layout_text(
        views.post(bet, await bot.bets.repo.stakes(bet.id), bot.bets.clock())
    )
    assert f"-# <@{B.id}> $3K • and 1 more" in text


async def test_a_close_repost_meanwhile_cancels_a_waiting_move(cog, bot, no_gap):
    bet, card = await open_bet(cog, bot)
    await cog.on_message(said())
    sticky = cog._sticky[bet.id]
    sticky.seen = rules.STICKY_AFTER  # a move is due...
    tools = await tools_for(cog, bot, card, MOD)
    await press(tools, "End betting now", interaction(bot, MOD))  # ...but this moves it
    closed = (await bot.bets.repo.get(bet.id)).message_id
    await cog._move_down(bet.id, sticky)
    assert (await bot.bets.repo.get(bet.id)).message_id == closed


async def test_a_given_back_card_lists_nobody(cog, bot):
    bet, card = await open_bet(cog, bot)
    await stake(cog, bot, card, A, "Win", "1000")
    tools = await tools_for(cog, bot, card, MOD)
    await press(tools, "Cancel bet", interaction(bot, MOD))
    assert f"<@{A.id}> $1K" not in await shown(bot, bet.id)


# ---------------- /bets ----------------


async def test_bets_lists_whats_going_on_with_links(cog, bot):
    await cog.list_bets.callback(cog, empty := interaction(bot, A))
    assert "No bets right now" in layout_text(empty.sent[0]["view"])

    first, card = await open_bet(cog, bot, minutes="30")
    await stake(cog, bot, card, A, "Win", "2000")
    await stake(cog, bot, card, B, "Lose", "1000")
    second, other = await open_bet(cog, bot)
    tools = await tools_for(cog, bot, other, MOD)
    await press(tools, "End betting now", interaction(bot, MOD))
    second = await bot.bets.repo.get(second.id)

    await cog.list_bets.callback(cog, listed := interaction(bot, A))
    [reply] = listed.sent
    text = layout_text(reply["view"])
    assert reply["ephemeral"]
    assert text.count("**Will we win?**") == 2
    assert "Betting closes" in text and "waiting for the winner to be picked" in text
    assert "$3,000 from 2 people" in text and "No bets on it yet" in text
    assert "You have $2,000 on Win" in text  # only on the one A bet on
    links = [c.url for c in items(reply["view"]) if getattr(c, "url", None)]
    assert links == [
        f"https://discord.com/channels/5/7/{first.message_id}",
        f"https://discord.com/channels/5/7/{second.message_id}",
    ]
    await assert_books_balance(bot, A.id, B.id)


async def test_bets_hides_bets_in_channels_you_cant_see(cog, bot):
    await open_bet(cog, bot)
    bot.channel.permissions_for = lambda member: SimpleNamespace(view_channel=False)
    await cog.list_bets.callback(cog, listed := interaction(bot, A))
    assert "No bets right now" in layout_text(listed.sent[0]["view"])


async def test_bets_fits_a_full_server_of_long_bets(cog, bot):
    long = "Will " + "*" * 190 + "?"  # escaping doubles it
    for n in range(rules.OPEN_LIMIT):
        await open_question(cog, bot, long, "Yes\nNo", by=[MOD, A, B, C, OPENER][n % 5])
    await cog.list_bets.callback(cog, listed := interaction(bot, A))
    assert layout_text(listed.sent[0]["view"]).count("Jump to bet") == 0  # links
    assert (
        len([c for c in items(listed.sent[0]["view"]) if getattr(c, "url", None)]) == 10
    )


# ---------------- Add time ----------------


def test_add_time_fits_betting_within_an_hour_from_now():
    assert rules.parse_extra("", left=2) == rules.EXTEND_BY
    assert rules.parse_extra("10m", left=2) == 10
    assert rules.parse_extra("1", left=58) == 1
    with pytest.raises(rules.BadForm):
        rules.parse_extra("3", left=58)  # only 2 left of the hour
    for typed in ("0", "59", "soon"):
        with pytest.raises(rules.BadForm):
            rules.parse_extra(typed, left=2)
    with pytest.raises(rules.BadForm):
        rules.parse_extra("1", left=60)
    assert rules.parse_extra("10 mins", left=2) == 10
    # at most 3 hours in all: 170 minutes in with 5 left, 5 more fit
    assert rules.parse_extra("5", left=5, since_open=170) == 5
    with pytest.raises(rules.BadForm):
        rules.parse_extra("1", left=5, since_open=175)


async def add_time(cog, bot, card, typed: str, user=MOD):
    tools = await tools_for(cog, bot, card, user)
    await press(tools, "Add time", click := interaction(bot, user))
    [form] = click.modals
    fill(form, "minutes", typed)
    await form.on_submit(submitted := interaction(bot, user))
    return tools, submitted, form


async def test_add_time_keeps_betting_open_longer(cog, bot):
    bet, card = await open_bet(cog, bot)  # 2 minutes
    tools, _, form = await add_time(cog, bot, card, "")
    assert form.children[0].description.startswith("Betting closes in 2 min")
    later = await bot.bets.repo.get(bet.id)
    assert later.closes_at == bet.closes_at + rules.EXTEND_BY * MIN
    assert "Betting now closes" in layout_text(tools)
    assert "Betting closes" in await shown(bot, bet.id)  # the card says so too
    _, refused, _ = await add_time(cog, bot, card, "90")
    assert (
        refused.sent[0]["ephemeral"]
        and "Add 1 to" in refused.sent[0]["embed"].description
    )


async def test_no_adding_time_once_betting_has_ended(cog, bot):
    bet, card = await open_bet(cog, bot)
    tools = await tools_for(cog, bot, card, MOD)
    assert labels(tools)["Add time"] is False
    await press(tools, "End betting now", interaction(bot, MOD))
    assert labels(tools)["Add time"] is True  # greyed out


async def test_a_new_close_time_gets_a_new_timer(cog, bot, monkeypatch):
    bet, card = await open_bet(cog, bot)
    monkeypatch.setattr(bot, "application_id", 1)  # live: timers run
    bot.wait_until_ready = lambda: asyncio.sleep(0)
    cog._close_on_time(bet)
    old = cog._timers[bet.id]
    await add_time(cog, bot, card, "5")
    new = cog._timers[bet.id]
    await asyncio.sleep(0)  # the old timer's cleanup runs
    assert old.cancelled() and cog._timers.get(bet.id) is new
    new.cancel()


async def test_add_time_never_reopens_betting_a_mod_ended(cog, bot):
    bet, card = await open_bet(cog, bot, by=OPENER)
    tools = await tools_for(cog, bot, card, OPENER)
    await press(tools, "Add time", click := interaction(bot, OPENER))
    [form] = click.modals  # the form is open...
    mod_tools = await tools_for(cog, bot, card, MOD)
    await press(mod_tools, "End betting now", interaction(bot, MOD))  # ...meanwhile
    ended = await bot.bets.repo.get(bet.id)
    fill(form, "minutes", "10")
    await form.on_submit(interaction(bot, OPENER))
    assert (await bot.bets.repo.get(bet.id)).closes_at == ended.closes_at
    assert "already ended" in layout_text(tools)


async def test_winners_share_what_the_losing_side_bet(cog, bot):
    """The $7,194 bet of 2027-01-01: $5,000 on Yes, $2,194 on No. The card
    names the $5,000 and each winner's gain, not the whole pot."""
    _, card = await open_bet(cog, bot, by=OPENER)
    await stake(cog, bot, card, A, "Win", "5000")
    await stake(cog, bot, card, B, "Lose", "2000")
    await stake(cog, bot, card, C, "Lose", "122")
    await stake(cog, bot, card, MOD, "Lose", "72")
    tools = await tools_for(cog, bot, card, OPENER)
    await press(tools, "End betting now", interaction(bot, OPENER))
    asked = await pick(cog, bot, "Lose", OPENER, confirm=False)
    assert (
        "3 people on it share the $5,000 bet on **Win**, and get their own stakes back."
    ) in layout_text(asked)
    await press(asked, "Confirm", interaction(bot, OPENER))
    text = await shown(bot)
    assert (
        "3 winners shared the $5,000 bet on **Win**: <@3> +$4,558, <@4> +$278, "
        "<@1> +$164"
    ) in text
    assert "own stakes back too" in text
    await assert_books_balance(bot, A.id, B.id, C.id, MOD.id, OPENER.id)
