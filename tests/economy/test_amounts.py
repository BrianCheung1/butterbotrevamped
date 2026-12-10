"""Typed amounts: 5000, 5k, 2.5m, 50%, half, all."""

import pytest

from butterbot.features.economy import errors
from butterbot.features.economy import rules as r


@pytest.mark.parametrize(
    "text, expected",
    [
        ("5000", 5_000), (" 5,000 ", 5_000), ("1_000", 1_000), ("5k", 5_000),
        ("5K", 5_000), ("2.5m", 2_500_000), ("1.25k", 1_250), ("1b", 10**9),
        (".5k", 500), ("2.5m", 2_500_000),
    ],
)  # fmt: skip
def test_numbers(text, expected):
    assert r.parse_number(text) == expected


@pytest.mark.parametrize(
    "text", ["", "abc", "5.5", "5kk", "k", "1.2.3k", "²", "-5", "5e3", "five"]
)
def test_not_numbers(text):
    assert r.parse_number(text) is None


@pytest.mark.parametrize(
    "text, expected",
    [("50%", 50), ("100%", 100), ("1%", 1), ("half", 50), ("ALL", 100),
     ("all in", 100), ("max", 100), ("0%", None), ("101%", None), ("%", None)],
)  # fmt: skip
def test_percents(text, expected):
    assert r.parse_percent(text) == expected


@pytest.mark.parametrize(
    "text, wallet, expected",
    [("5k", 10_000, 5_000), ("50%", 10_001, 5_000), ("half", 3, 1),
     ("all", 777, 777), ("1%", 50, 1)],
)  # fmt: skip
def test_parse_amount(text, wallet, expected):
    assert r.parse_amount(text, wallet) == expected


@pytest.mark.parametrize(
    "text, wallet, error",
    [("5k", 4_999, errors.InsufficientFunds), ("abc", 100, errors.UnreadableAmount),
     ("0", 100, errors.InvalidAmount), ("all", 0, errors.NothingAvailable),
     ("5", 0, errors.NothingAvailable)],
)  # fmt: skip
def test_parse_amount_refusals(text, wallet, error):
    with pytest.raises(error):
        r.parse_amount(text, wallet)


def test_unreadable_message_names_the_text():
    e = errors.UnreadableAmount("lots`")
    assert "`lots`" in e.message and "5k" in e.message
