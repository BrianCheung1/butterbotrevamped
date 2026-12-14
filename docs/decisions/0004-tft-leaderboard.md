# 0004: The TFT leaderboard works like the Valorant one

## Context

`/tft stats` saves every player it looks up (`tft_players`). PR 3 of the TFT plan adds a
leaderboard, a rank refresh job and a nightly post, which touches the Daily leaderboards
notification (channels feature, decision 0003).

## Options

1. **Like Valorant:** one board of everyone looked up, `/tft leaderboard`, ranks refreshed
   every 6 hours, and a nightly post as a new Daily leaderboards event (`TFT_BOARD`).
   Servers that never chose their events get it too (NULL means all).
2. **Command and rank job only**, no nightly post.
3. **A board per server:** a new table linking players to servers.

## Choice

Option 1 (owner, 2026-12-14). No post when nobody is ranked. Names are shown as Riot writes
them (`shown_name`/`shown_tag` columns; the keys stay lower-case).

## Why

Same model as the Valorant board, so players and mods see one way of doing it. Revisit
(option 3) if servers want only their own members.
