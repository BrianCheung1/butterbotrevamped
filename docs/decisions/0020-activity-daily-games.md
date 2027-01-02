# 0020: The Activity's daily games, starting with a blackjack run

## Context

With the Activity signing people in (decision 0019), the owner wanted games people
compete in, with leaderboards that bring them back: simple and repeated. Daily games
with the same challenge for everyone do that (one go a day, a fresh board each day and
week, a streak, a result others see). The first is a blackjack run. Scores have to be
worked out by the bot, not the page, or anyone could send a fake score.

## Options

1. **Which games first.** (a) Blackjack run only, building the shared parts with it;
   word race and a coin flip streak next, each its own PR. (b) All three at once.
2. **Where scores go.** (a) One shared table, `activity_scores(game, day, user_id, ...)`:
   every daily game uses the same boards and streak code. (b) A table per game: each
   keeps its own details, with boards written for each.
3. **How everyone gets the same cards.** (a) One shuffled deck for the whole run: after
   the first hit, players are on different cards. (b) A fresh deck each hand: each hand
   starts the same, but the dealer's draws still depend on the player's. (c) A fresh
   deck each hand with separate piles for the player and the dealer: everyone faces the
   same cards, and only their choices differ.
4. **Length.** 3, 5 or 10 hands.
5. **A result card** in the channel when a run ends, or none.

## Choice

1a, 2a, 3c, 5 hands and a result card (owner, 2027-01-02).

- `butterbot/features/dailygames/` (no cog): `rules.py` (the day, the deal, the streak),
  `blackjack_run.py` (a run as a list of moves, replayed on the day's deal),
  `repository.py` (`activity_scores`), `service.py`, `views.py` (the result card).
- The deal for hand N of a day comes from HMAC(key, day:N:player|dealer), where the key is
  made from `DISCORD_CLIENT_SECRET`. The page only ever gets cards already dealt (the
  dealer's second card shows as "?" until the hand ends), so nobody can see ahead.
- A run is saved as its moves (`detail`), so a restart loses nothing; `score` is set when
  it ends. A run still open at midnight can finish in the first 10 minutes of the next day.
- Boards: Today (the day's chips) and This week (chips added up since Monday, so playing
  every day counts), for the server the Activity was opened in (everyone in a DM).
  Equal scores share a place.
- The result card (`ResultCard`, lasting) goes to the channel the Activity was opened
  from, if the player can see it and the bot can post there. Its Play button opens the
  Activity (`launch_activity`).
- `BlackjackGame` takes an optional `dealer_deck` for the separate dealer pile;
  `/blackjack` is unchanged.

## Why

A shared table keeps each new daily game small (its rules and its screen). Separate
piles make the board measure how people played, not who got the lucky shuffle. Known
gap: a player who has finished can tell a friend today's cards; one run a day and new
cards each day keep that small. Revisit the key if the client secret is ever reset (the
day's cards change with it), and 2 if a game needs its own columns.
