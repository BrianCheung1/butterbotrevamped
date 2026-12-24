"""/link (decision 0010): which account a command means, the link table, linking
through the games, /link's card, and the form a half-typed command opens."""

import pytest

from butterbot.features.riot import rules
from butterbot.features.riot.cog import Riot
from butterbot.features.riot.repository import LinkRepository
from butterbot.features.riot.rules import Found, Link, Pick
from butterbot.features.riot.service import Game, LinkError, LinkService
from butterbot.features.riot.views import AccountForm, LinkPanel
from tests.fakes import FakeBot, FakeInteraction, fill, labels, layout_text, press, tick

LINK = Link(1, "HeyGMoney", "Broke", "vp", "na", "tp", "na")

# ---------------- Which account ----------------


@pytest.mark.parametrize(
    "name, tag, expected",
    [
        (" @Bob ", " #NA1 ", ("Bob", "NA1")),
        ("Bob#NA1", None, ("Bob", "NA1")),
        ("Bob # NA1", "", ("Bob", "NA1")),
        (None, None, ("", "")),
    ],
)
def test_a_typed_riot_id_is_tidied(name, tag, expected):
    assert rules.clean(name, tag) == expected


def test_a_whole_riot_id_is_looked_up_as_typed():
    assert rules.pick("Amy", "EU2", LINK) == Pick("Amy", "EU2")


def test_leaving_the_name_out_means_your_link():
    assert rules.pick(None, None, LINK) == Pick("HeyGMoney", "Broke", linked=True)


def test_leaving_the_name_out_without_a_link_asks_and_offers_to_save():
    assert rules.pick(None, None, None) == Pick(form=True, save=True)


def test_half_a_riot_id_asks_for_the_rest_without_replacing_a_link():
    assert rules.pick("Amy", None, LINK) == Pick("Amy", "", form=True, save=False)
    assert rules.pick(None, "EU2", None) == Pick("", "EU2", form=True, save=True)


# ---------------- The table ----------------


async def test_a_link_is_saved_replaced_renamed_and_removed(db):
    repo = LinkRepository(db)
    assert await repo.get(1) is None
    await repo.save(LINK)
    assert (await repo.get(1)).riot_id == "HeyGMoney#Broke"
    await repo.save(Link(1, "Amy", "EU2"))
    assert (await repo.get(1)).riot_id == "Amy#EU2"  # one link each
    await repo.rename(1, "Amy2", "EU3")
    assert (await repo.get(1)).riot_id == "Amy2#EU3"
    await repo.delete(1)
    assert await repo.get(1) is None


async def test_a_link_reads_the_saved_ranks(db):
    async with db.transaction():
        await db.connection.execute(
            "INSERT INTO valorant_players (name, tag, rank, elo) VALUES (?, ?, ?, ?)",
            ("heygmoney", "broke", "Diamond 1", 83),
        )
        await db.connection.execute(
            "INSERT INTO tft_players (name, tag, region, puuid, rank, lp, updated_at)"
            " VALUES ('heygmoney', 'broke', 'na', 'tp', 'Platinum II', 51, '2026-12-24')"
        )
    repo = LinkRepository(db)
    await repo.save(LINK)
    link = await repo.get(1)
    assert (link.valorant_rank, link.valorant_rr) == ("Diamond 1", 83)
    assert (link.tft_rank, link.tft_lp) == ("Platinum II", 51)


# ---------------- Linking through the games ----------------


def game(found=None, error=None, opened=None):
    async def find(name, tag, region):
        if error:
            raise LinkError(error)
        return found

    async def open_stats(interaction, link):
        opened.append(link)

    return Game(find, open_stats)


@pytest.fixture
def links(db):
    return LinkService(LinkRepository(db))


async def test_linking_saves_each_games_own_id(links):
    links.register("valorant", game(Found("HeyGMoney", "Broke", "vp", "na")))
    links.register("tft", game(Found("heygmoney", "broke", "tp", "na")))
    link = await links.link(1, "heygmoney", "broke")
    assert link.riot_id == "HeyGMoney#Broke"  # Valorant's spelling comes first
    assert (link.valorant_puuid, link.tft_puuid) == ("vp", "tp")


async def test_one_game_is_enough(links):
    links.register("valorant", game(error="The Valorant API isn't responding."))
    links.register("tft", game(Found("Amy", "EU2", "tp", "euw")))
    link = await links.link(1, "Amy", "EU2")
    assert link.riot_id == "Amy#EU2" and link.valorant_puuid is None


async def test_an_account_no_game_finds_isnt_linked(links):
    links.register("valorant", game(None))
    with pytest.raises(LinkError, match="wasn't found"):
        await links.link(1, "Nobody", "X")
    assert await links.get(1) is None


async def test_a_game_that_cant_answer_says_so(links):
    links.register("valorant", game(error="Too many requests."))
    links.register("tft", game(None))
    with pytest.raises(LinkError, match="Too many requests"):
        await links.link(1, "Amy", "EU2")


async def test_half_a_riot_id_cant_be_linked(links):
    with pytest.raises(LinkError, match="name and the tag"):
        await links.link(1, "Amy", "")


async def test_a_renamed_account_is_followed(links):
    await links.save(LINK)
    await links.seen(LINK, "valorant", Found("NewName", "Broke", "vp", "na"))
    assert (await links.get(1)).riot_id == "NewName#Broke"


async def test_unlinking_returns_the_old_link(links):
    await links.save(LINK)
    assert (await links.unlink(1)).riot_id == LINK.riot_id
    assert await links.get(1) is None and await links.unlink(1) is None


async def test_opening_an_unlinked_player_says_who(links):
    problem = await links.open("valorant", FakeInteraction(), 9, "**Bob**")
    assert problem.startswith("**Bob** hasn't linked")


async def test_opening_a_linked_player_shows_their_stats(links):
    opened = []
    links.register("valorant", game(opened=opened))
    await links.save(LINK)
    assert await links.open("valorant", FakeInteraction(), 1) is None
    assert opened[0].riot_id == LINK.riot_id


# ---------------- /link ----------------


@pytest.fixture
def cog(db):
    bot = FakeBot(db)
    bot.riot_links.register("valorant", game(Found("HeyGMoney", "Broke", "vp", "na")))
    return Riot(bot)


async def test_link_without_a_name_shows_you_arent_linked(cog):
    i = FakeInteraction()
    await cog.link.callback(cog, i, None, None, None)
    [reply] = i.sent
    assert reply["ephemeral"] and "Not linked yet" in layout_text(reply["view"])


async def test_link_links_and_shows_unlink(cog):
    i = FakeInteraction()
    await cog.link.callback(cog, i, "heygmoney", "broke", None)
    [reply] = i.followups
    assert reply["ephemeral"]
    panel = reply["view"]
    assert "HeyGMoney#Broke" in layout_text(panel) and "Linked" in layout_text(panel)
    await press(panel, "Unlink", FakeInteraction())
    assert await cog.links.get(1) is None and "Unlinked" in layout_text(panel)


async def test_link_says_why_it_couldnt(cog):
    cog.links.register("valorant", game(None))
    i = FakeInteraction()
    await cog.link.callback(cog, i, "nobody", "x", None)
    [refusal] = i.followups
    assert refusal["ephemeral"] and "wasn't found" in refusal["embed"].description


def test_the_link_card_says_what_linking_does():
    panel = LinkPanel(LINK, 1, unlink=None)
    panel.redraw()
    assert "doesn't prove you own it" in layout_text(panel)


# ---------------- The form ----------------


async def test_the_form_hands_back_what_was_typed():
    got = []

    async def submit(interaction, name, tag, region, save):
        got.append((name, tag, region, save))

    form = AccountForm(submit, name="Amy", save=False)
    assert "Save as my account" in labels(form)
    assert form.name.default == "Amy" and form.tag.default is None
    fill(form, "name", "Amy")
    fill(form, "tag", "EU2")
    fill(form, "region", " EU ")
    tick(form, "save")
    await form.on_submit(FakeInteraction())
    assert got == [("Amy", "EU2", "eu", True)]


# ---------------- /profile's buttons ----------------


def test_the_card_shows_each_games_saved_rank():
    from dataclasses import replace

    from butterbot.features.riot.views import link_lines

    ranked = replace(LINK, valorant_rank="Diamond 1", valorant_rr=83, tft_rank="Gold I")
    assert link_lines(ranked).splitlines() == [
        "🔗 **HeyGMoney#Broke**",
        "🎯 Valorant `Diamond 1` `83 RR`",
        "🧩 TFT `Gold I`",
    ]


async def test_a_stats_button_opens_the_players_stats_after_a_restart(db):
    from types import SimpleNamespace

    from butterbot.features.riot.views import StatsButton

    bot = FakeBot(db)
    opened = []
    bot.riot_links.register("tft", game(opened=opened))
    await bot.riot_links.save(LINK)
    button = await StatsButton.from_custom_id(None, None, {"game": "tft", "user": "1"})
    i = FakeInteraction()
    i.client = bot
    await button.callback(i)
    assert opened[0].riot_id == LINK.riot_id

    unlinked = await StatsButton.from_custom_id(
        None, None, {"game": "tft", "user": "7"}
    )
    i = FakeInteraction()
    i.client = SimpleNamespace(riot_links=bot.riot_links)
    await unlinked.callback(i)
    assert i.sent[0]["ephemeral"] and "hasn't linked" in i.sent[0]["embed"].description
