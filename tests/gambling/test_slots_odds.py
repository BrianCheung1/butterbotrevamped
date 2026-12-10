"""Counts every one of the 8^9 slot boards (grouped by symbol pattern) to pin
the return to player and check every advertised prize can happen."""

from collections import Counter

from butterbot.features.gambling import rules as r

OTHERS = len(r.SLOT_EMOJIS) - len(r.SPECIAL_EMOJIS)


def _patterns():
    """(board, number of real boards it stands for). Specials are 0..2; the
    other symbols are interchangeable, so they're labelled in first-use order."""
    out = []

    def rec(board: list[int], used: int) -> None:
        if len(board) == 9:
            ways = 1
            for i in range(used):
                ways *= OTHERS - i
            out.append((tuple(board), ways))
            return
        for s in range(3 + used + (1 if used < OTHERS else 0)):
            board.append(s)
            rec(board, max(used, s - 2) if s >= 3 else used)
            board.pop()

    rec([], 0)
    return out


def _distribution() -> Counter:
    specials = r.SPECIAL_EMOJIS
    others = [e for e in r.SLOT_EMOJIS if e not in specials]
    symbol = specials + others
    dist: Counter = Counter()
    for pattern, ways in _patterns():
        out = r.judge_slots([symbol[s] for s in pattern])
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
