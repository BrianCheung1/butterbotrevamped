# Plan

The agreed order of work. Each slice in "Up next" is one PR, small enough for one session.
When a slice's PR is done, it ticks the slice off here: move it to "Done" with its PR number.
Check a slice against the code before starting it; this file can go stale.

## Up next

Components V2 and modals (decision 0005), in this order:

- [ ] **V2 `/tft stats`** (the TFT board) and a Refresh button. From the UI review: no
  link in the heading (give tactics.tools its button only); the Last 10 squares keep their
  place text.
- [ ] **V2 `/profile`, blackjack and the lottery panel.** From the UI review: blackjack
  buttons on two rows, a grey (not blurple) disabled Split, no blank gap in the result card;
  lottery Buy buttons show the price, "Buy amount…" not "Buy…", the ticket count and the
  "+$… from N tickets" line agree, Past jackpots uses a Discord date; `/player` says
  "Level 10, 0% of the way to 11" and drops the raw user id.
- [ ] **V2 for the remaining embed screens:** `/valorant leaderboard`, `/tft leaderboard`,
  `/bank`, `/stats`, `/bot-stats`, `/movie list`, `/steal`. Lines, not 3-across inline
  fields (they crush on phones: "Bot / created", "62% / wins"); leaderboard rows short
  enough not to wrap (drop "updated", freshness in the footer); no Previous/Next on a
  one-page list; `/bot-stats` uptime said once.
- [ ] **Consistency pass:** "Butterbot" everywhere (not "ButterBot"); one W/L format
  ("1W-5L-0D"); a plural helper instead of "ticket(s)", "player(s)"; `/notifications` says
  "On · #channel" / "Off" with grey Change buttons, not a 🟢 dot and green buttons; the
  Valorant "Last 10" squares get text or a count beside them; the Valorant scoreboard key
  moves up next to the teams.

- [ ] **Valorant game-ended alerts:** post a short summary when a linked player finishes a
  Competitive game (poll the match lists, busier players more often). Needs a decision: it
  adds a table for who's watched and where to post.
- [ ] **Split `valorant/rules.py`** (about 900 lines: ranks, MMR, totals, saved games).
  Needs a decision: splitting a module.

## Done

- [x] #103 V2 `/valorant stats`: a card per tab, a card per team on scoreboards, Refresh (1.45.0)
- [x] #102 V2 `/valorant mmr`: one card with its chart, a time menu and Refresh (1.44.0)
- [x] #101 V2 `/notifications` and `/shop`: a button beside each row (1.43.0)
- [x] #100 V2 groundwork (`core/layout.py`, `OwnedLayout`); `/help` is the first V2 screen (1.42.0)
- [x] #99 Daily leaderboard buttons last for good (`DynamicItem`); one tab style (1.41.0)
- [x] #98 Forms show what you can afford; Change bet under every game result (1.40.0)
- [x] #97 TFT place chart with a box per game (1.39.1)
- [x] #96 `/tft leaderboard`, a 6-hour rank refresh and a nightly post (1.39.0)
- [x] #95 `/tft stats` Comps and Units tabs, and a page per comp (1.38.0)
- [x] #71 `/tft stats` with Overview and Matches tabs, saved games, Community Dragon names (1.37.0)
- [x] #93 `/notifications` overview with a page per notification; event menus for the mod log and Daily leaderboards (1.36.0)
- [x] #92 Choose which mod log events each server gets; mod log works in threads (1.35.0)
- [x] #91 Role logs say who did it and show the role as a mention (1.34.1)
- [x] #90 Tests for the blackjack buttons and `/blackjack`; cog coverage 82% to 93%, views 86% to 96% (internal)
- [x] #89 Tests close their backup connections; a leaked connection fails the run; `movies.notes` dropped (internal)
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
