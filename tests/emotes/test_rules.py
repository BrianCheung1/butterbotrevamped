"""Where an emote comes from and what it's called."""

import pytest

from butterbot.features.emotes.rules import (
    EmoteError,
    Known,
    Source,
    by_name,
    clean_name,
    parse,
    prepare,
    suggestions,
)


def test_custom_emoji():
    source = parse("<a:party:123>")
    assert source == Source("https://cdn.discordapp.com/emojis/123.gif", "party", True)
    assert parse("<:smile:5>", name="grin").name == "grin"


def test_url_names_come_from_the_file():
    source = parse("https://example.com/img/Cool-Cat.PNG?size=1")
    assert source.name == "cool_cat"
    assert source.discord_emoji is False


def test_animated_discord_webp_becomes_gif():
    source = parse("https://media.discordapp.net/emojis/987.webp?animated=true")
    assert source.url == "https://media.discordapp.net/emojis/987.gif"
    assert source.discord_emoji is True


@pytest.mark.parametrize(
    "value", ["javascript:alert(1)", "file:///etc/x.png", "https://e.com/a.svg", "hi"]
)
def test_bad_sources_are_refused(value):
    with pytest.raises(EmoteError):
        parse(value)


def test_attachments():
    assert parse(None, None, "Dog.jpg", "https://cdn/x").name == "dog"
    with pytest.raises(EmoteError):
        parse(None, None, "notes.txt", "https://cdn/x")
    with pytest.raises(EmoteError):
        parse(None)


def test_clean_name():
    assert clean_name(" my emote! ") == "my_emote_"
    assert len(clean_name("a" * 50)) == 32
    with pytest.raises(EmoteError):
        clean_name("!")


def test_prepare_rejects_big_files():
    with pytest.raises(EmoteError):
        prepare(Source("https://e/a.png", "a", False), b"0" * (256 * 1024 + 1))


KNOWN = [
    Known("pogchamp", 2, False, "Apes"),
    Known("pog", 1, True, "Apes"),
    Known("superpog", 3, False, "Cats"),
    Known("wave", 4, False, "Cats"),
]


def test_suggestions_put_names_starting_with_it_first():
    assert suggestions(KNOWN, ":POG") == [
        ("pog (from Apes)", "<a:pog:1>"),
        ("pogchamp (from Apes)", "<:pogchamp:2>"),
        ("superpog (from Cats)", "<:superpog:3>"),
    ]
    assert len(suggestions(KNOWN, "")) == 4  # nothing typed: everything, by name
    many = [Known(f"e{i}", i, False, "S") for i in range(40)]
    assert len(suggestions(many, "e")) == 25  # an autocomplete's limit


def test_a_typed_name_is_found_only_when_its_one_emoji():
    assert by_name(KNOWN, ":Wave:").code == "<:wave:4>"
    assert by_name(KNOWN, "po") is None  # not a whole name
    twice = [*KNOWN, Known("wave", 5, False, "Dogs")]
    assert by_name(twice, "wave") is None  # which one would be a guess
    assert parse(by_name(KNOWN, "pog").code).url.endswith("/1.gif")  # animated
