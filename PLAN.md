# Plan

The agreed order of work. Each slice in "Up next" is one PR, small enough for one session.
When a slice's PR is done, it ticks the slice off here: move it to "Done" with its PR number.
Check a slice against the code before starting it; this file can go stale.

## Up next

- [ ] **Tests for the blackjack buttons and `/blackjack` cog:** cover Hit, Stand, Double down,
  Split, Fold, the timeout refund and the "Play again pressed twice" guard
  (`gambling/views.py` about lines 390-456, `gambling/cog.py` about 120-150); each money
  test ends with `assert_books_balance`. Cog 83% and views 86% today. Tests only, internal.
- [ ] **Close leaked test connections; fail the suite on leaks:** `tests/backups/test_backups.py`
  never closes the connections `repository.unpack()` returns (3 places), which prints
  `ResourceWarning: unclosed database` on every run. Close them, then make pytest turn
  `ResourceWarning` into an error (`pyproject.toml`). Also settle `movies.notes`, a column
  nothing reads: use it or add it to `UNUSED_COLUMNS`. Internal.
- [ ] **TFT `/tft stats`:** rebase draft PR #71 on `main` and bump it to the next version once
  the Riot key (`RIOT_KEY`) works; check real match JSON on the server, then merge.
- [ ] **Valorant game-ended alerts:** post a short summary when a linked player finishes a
  Competitive game (poll the match lists, busier players more often). Needs a decision: it
  adds a table for who's watched and where to post.
- [ ] **Split `valorant/rules.py`** (about 900 lines: ranks, MMR, totals, saved games).
  Needs a decision: splitting a module.

## Done

- [x] Local `.venv` rebuilt on Python 3.13 with a `uv`-managed Python (local only, no PR)
- [x] #88 Tests for the `/player` Items and Refund bet pickers; views coverage 77% to 89% (internal)
- [x] #87 Lottery panels moved to `views.py`; draw path tested, cog coverage 72% to 91% (internal)
- [x] #86 Linux commands in `CLAUDE.md` and `README.md` (internal)
- [x] #85 Map and agent lines say which games their round stats come from (1.34.0)
- [x] #84 Weapons tab says "main gun in N rounds" (1.33.0)
- [x] #81 Scoreboards show each team's average rank and parties, and a "Your game" field (1.32.0)
- [x] #80 Trade stats read both ways with counts and shares (1.31.0)
- [x] #79 Round-log stats: rounds lost after dying first, trades, buy rounds, spike sites (1.30.0)
- [x] #78 Saved games keep a round log (internal)
- [x] #77 Backups over 9.5 MB post in parts (internal)
- [x] #76 Placement, MVPs, streaks, party and lobby ranks in `/valorant stats` (1.29.0)
- [x] #75 Most played map and agent on the Overview (1.28.0)
- [x] #74 Removed the "This act" record line (1.27.0)
- [x] #73 `/emote delete` lists the emojis and returns to the list after each delete (1.26.0)
