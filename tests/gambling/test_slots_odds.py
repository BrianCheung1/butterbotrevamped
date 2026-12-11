"""Counts every one of the 8^9 slot boards to pin the return to player and
check every advertised prize can happen.

A board's result only depends on which cells match and which of those groups
are special fruits, not on which fruit is which. So the boards are grouped by
how the 9 cells split into matching groups (21,147 ways) and which groups are
specials, and the real judge_slots scores one board of each kind.
"""

import itertools
from collections import Counter
from math import perm

from butterbot.features.gambling import rules as r


def _splits():
    """Every way to split the 9 cells into groups of matching symbols: the
    group of each cell, groups numbered in first-use order, and the count."""
    out = []

    def rec(cells: list[int], groups: int) -> None:
        if len(cells) == 9:
            out.append((tuple(cells), groups))
            return
        for g in range(groups + 1):
            cells.append(g)
            rec(cells, max(groups, g + 1))
            cells.pop()

    rec([], 0)
    return out


def _distribution() -> Counter:
    specials = r.SPECIAL_EMOJIS
    others = [e for e in r.SLOT_EMOJIS if e not in specials]
    dist: Counter = Counter()
    for cells, groups in _splits():
        for j in range(min(groups, len(specials)) + 1):
            if groups - j > len(others):
                continue
            # Real boards like this one: which specials and others fill the groups.
            ways = perm(len(specials), j) * perm(len(others), groups - j)
            for chosen in itertools.combinations(range(groups), j):
                fill_special, fill_other = iter(specials), iter(others)
                symbol = [
                    next(fill_special) if g in chosen else next(fill_other)
                    for g in range(groups)
                ]
                out = r.judge_slots([symbol[g] for g in cells])
                dist[(out.kind, out.multiplier)] += ways
    return dist


def test_slots_returns_about_96_percent_and_every_prize_can_hit():
    dist = _distribution()
    total = sum(dist.values())
    assert total == 8**9
    ev = sum((m if kind != "none" else -1) * n for (kind, m), n in dist.items())
    rtp = 1 + ev / total
    assert 0.95 <= rtp <= 0.97, rtp
    paid = {m for (kind, m) in dist if kind == "fruits"}
    assert paid == set(r.FRUIT_REWARDS.values())
