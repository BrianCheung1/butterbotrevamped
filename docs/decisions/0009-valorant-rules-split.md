# 0009: Valorant's rules split into a package

## Context

`features/valorant/rules.py` had grown to 962 lines in four parts: ranks and the
leaderboard, MMR history, match totals and details, and saved v4 games. Finding
anything meant scrolling past the other three. Splitting a module needs the owner's
choice (CLAUDE.md).

## Options

1. **Split by job into a `rules/` package:** `ranks.py` (ranks, times, periods,
   act names, leaderboard order), `mmr.py`, `matches.py` (v1/v2 matches, totals,
   match details) and `games.py` (saved v4 games). `rules/__init__.py` re-exports
   every name, so `rules.parse_time` works everywhere without touching the callers.
2. **Take out only the saved games** (the largest part) and leave the rest.
3. **Leave it.**

## Choice

Option 1 (owner, 2026-12-24).

- The files depend one way: `mmr`, `matches` and `games` import from `ranks`, and
  `games` imports `MatchDetail` from `matches`. `act_label` moved to `ranks`, which
  needs it for a peak's act.
- Callers keep importing `rules`; new code may import the file it needs.
- `tests/test_architecture.py` checks every file in a `rules/` folder for Discord and
  database imports, like a `rules.py`.

## Why

Each file covers one job and stays a few hundred lines, and nothing outside changed.
Another feature whose `rules.py` grows too big can split the same way.
