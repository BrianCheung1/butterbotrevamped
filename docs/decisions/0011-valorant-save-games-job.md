# 0011: One job saves leaderboard players' Valorant games

## Context

Games were saved in the background by two jobs reading two lists:

- **Refresh ranks** (every 6 hours) read Riot's match list (live, a few weeks
  deep, several requests a player) and saved up to 40 games from the last 14
  days, then 20 older ones a run, shared by everyone.
- **Backfill stored** (every 5 minutes) read HenrikDev's stored list (years
  deep, one request a player, once a day) and saved 20-40 games a run.

Both download each game the same way. Split in two, they left gaps: a new game
waited up to 6 hours; a game past 14 days on Riot's list waited for the 20
older a run (BTS STAN's Dec 4-11 games); a player added after the day's stored
read waited up to a day; every restart read all the stored lists again; the
Jobs tab had two lines for one backlog.

## Options

1. **Keep both jobs**, and read a new player's stored list on the next run.
   Fixes one gap.
2. **Keep both, and drop the 14-day cut** on the 6-hour job. Old games still
   wait 6 hours between runs.
3. **One "Download games" job** every 5 minutes, one queue newest first, from each
   player's HenrikDev stored list and the top of Riot's match list, both read
   every 6 hours (a new player's on the next run), the queue kept over a
   restart. Refresh ranks only refreshes ranks.

The stored list alone would be enough when HenrikDev's store is current (it
was for the players checked), but would leave a just-played game unsaved if
HenrikDev fell behind; the top of Riot's list (one request a player every 6
hours) covers that.

## Choice

Option 3, with the Riot list check (owner, 2026-12-25). Lookups keep reading
Riot's list themselves for the newest games; the refetch job stays (it stops
once every saved game is current, and redownloads them if the saved format
changes).

## Why

One queue, newest first, means new games always go before old ones and nothing
falls between two windows; one budget keeps the key's use predictable (about 27%,
53% through a big backlog); one line and estimate on the Jobs tab. Revisit if
HenrikDev's stored list stops being current or its rate limits change, or if the
6-hourly list reads start to crowd people's commands.
