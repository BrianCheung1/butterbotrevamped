# Plan

The agreed order of work. Each slice in "Up next" is one PR, small enough for one session.
When a slice's PR is done, it ticks the slice off here: move it to "Done" with its PR number.
Check a slice against the code before starting it; this file can go stale.

## Up next

- [ ] **Weapons wording:** on the `/valorant stats` Weapons tab, "held N rounds" becomes
  "main gun in N rounds" (`breakdowns.guns`).
- [ ] **Partial round data per line:** while older games are still downloading, map and agent
  lines say which of their games the sides and rounds come from ("from 3 of 5 games"),
  not only the footer.
- [ ] **TFT `/tft stats`:** rebase draft PR #71 on `main` and bump it to the next version once
  the Riot key (`RIOT_KEY`) works; check real match JSON on the server, then merge.
- [ ] **Valorant game-ended alerts:** post a short summary when a linked player finishes a
  Competitive game (poll the match lists, busier players more often). Needs a decision: it
  adds a table for who's watched and where to post.
- [ ] **Split `valorant/rules.py`** (about 900 lines: ranks, MMR, totals, saved games).
  Needs a decision: splitting a module.
- [ ] **Linux setup docs and Python 3.13 venv:** `CLAUDE.md` (Checks, coverage line) and
  `README.md` give only `.venv/Scripts/...`; add the `.venv/bin/...` commands. Rebuild the
  local `.venv` on Python 3.13 to match CI (`checks.yml`), `deploy/setup.sh` and
  `pyproject.toml` (it was 3.14).
- [ ] **Lottery panels out of the cog, and draw tests:** move `TicketModal`, `LotteryPanel` and
  `PublicPanel` from `lottery/cog.py` into `lottery/views.py`; test the draw path
  (`hold_draws`, `_tell_winner`, `refresh`, `close_all`, `close_idle_panels`) in
  `tests/lottery/`.
- [ ] **Tests for the `/player` fix panel's picker:** cover the Items (give or take a tool or
  title) and Refund bet menus in `player/views.py` (`_picker`), in `tests/player/`. Fix
  `player/views.py` only if the tests find a bug.

## Done

- [x] #81 Scoreboards show each team's average rank and parties, and a "Your game" field (1.32.0)
- [x] #80 Trade stats read both ways with counts and shares (1.31.0)
- [x] #79 Round-log stats: rounds lost after dying first, trades, buy rounds, spike sites (1.30.0)
- [x] #78 Saved games keep a round log (internal)
- [x] #77 Backups over 9.5 MB post in parts (internal)
- [x] #76 Placement, MVPs, streaks, party and lobby ranks in `/valorant stats` (1.29.0)
- [x] #75 Most played map and agent on the Overview (1.28.0)
- [x] #74 Removed the "This act" record line (1.27.0)
- [x] #73 `/emote delete` lists the emojis and returns to the list after each delete (1.26.0)
