# Plan

The agreed order of work. Each slice in "Up next" is one PR, small enough for one session.
When a slice's PR is done, it ticks the slice off here: move it to "Done" with its PR number.
Check a slice against the code before starting it; this file can go stale.

## Up next

- [ ] **Movie votes and Top rated:** "I want to watch" votes on a To watch movie (a
  `movie_votes` table, decision 0012), the most wanted first, and a Top rated tab of
  watched movies by the server's average.
- [ ] **Bets, next slices** (decision 0017; Win/Lose shipped in 1.108.0): kills and
  deaths over/under with a line suggested from recent games, then a best-bettors board
  and each player's betting record. Shares "a game ended" with the alerts below.
- [ ] **Mid-game odds:** a team's chance from the round score (9-6 on attack), from the
  saved games' round logs. The only prediction that measured as reliable (see Done).
- [ ] **Valorant game-ended alerts:** post a short summary when a linked player finishes a
  Competitive game (poll the match lists, busier players more often). Needs a decision: it
  adds a table for who's watched and where to post.

## Done

- [x] #207 Bets: `/bet valorant`, Win/Lose pool bets on a saved player's next game, settled from Riot's match list (1.108.0, decision 0017)
- [x] #186 Movie board: `/movie board` for the server (anyone adds and rates 1-10, whoever added it or a mod marks it watched), private movie cards, Full list tabs, Pick for tonight; `/movie list` and `/movie remove` removed (1.92.0, decision 0012)
- [x] #180-#183 **/valorant matchup** (1.88.0-1.89.0), removed in 1.90.0: no pre-match model was reliable. On 11,473 saved team games (each predicted from earlier games only, tested on the newest 20%) records, map/agent records, duo records and a 13-signal trained model all called 51-52% right, and a calibrated chance read 48.5-51.5% for nearly every lineup: Competitive matchmaking evens out what's known before a game. The round score does carry signal (the team ahead wins 64.5% after round 3, 87.7% after 18): see Mid-game odds.

- [x] #153 `/link`: Riot account links for Valorant and TFT, the account form, Valorant stats right-click, ranks on `/profile`, `/player` fix (1.75.0, decision 0010)
- [x] #152 Split `valorant/rules.py` into a `rules/` package: ranks, mmr, matches, games (decision 0009)
- [x] #114 Consistency pass: one record format, plurals, quieter `/notifications`, a count beside Last 10, scoreboard key on top (1.53.0)
- [x] #113 V2 `/movie list` and `/steal`: cards, the target menu inside, no page buttons on one page (1.52.0)
- [x] #112 V2 `/bank`, `/stats` and `/bot-stats`: lines instead of boxes side by side, tabs under the card (1.51.0)
- [x] #111 V2 `/valorant leaderboard` and `/tft leaderboard`: one-line rows, freshness in the footer, page buttons only with pages (1.50.0)
- [x] #110 V2 `/profile`, blackjack and the lottery panels; prices on Buy buttons, matching ticket counts (1.49.0)
- [x] #109 V2 `/tft stats`: a card per tab, Last game board, Refresh, tactics.tools as a button (1.48.0)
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
