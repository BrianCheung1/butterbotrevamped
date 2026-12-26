# Memory and speed

The bot runs on a server with **1 GB of RAM** (and 2 GB of swap) and answers everyone on
**one event loop**. Two things go wrong when that's forgotten:

- **Swap.** Once the bot outgrows RAM, parts of it are paged to disk and every command
  slows down. Discord gives a command 3 seconds to answer; past that the player sees
  "This interaction failed" (error 10062, Unknown interaction).
- **A blocked loop.** Work that runs on the loop without awaiting (parsing thousands of
  games, counting a board) freezes every command, for everyone, until it ends.

## Rules

1. **Count in the background, keep the result.** Work that goes through many saved games
   runs when the data changes (after the job that saved it, at startup), and commands only
   read the result. Games pied: `ValorantService.pi_board` is counted again only when
   games are read or the tracked players change; a click reuses it.
2. **During a command, read in chunks off the loop.** Read rows `READ_CHUNK` (100) at a
   time and parse them in `asyncio.to_thread`, keeping only what the screen needs
   (`GameRepository.raw_games`, `/valorant stats`). Never load every game at once.
3. **Don't cache what's read once.** A job that reads a big API answer once (a player's
   whole stored match list) passes `keep=False`, so it isn't held in the API cache.
4. **Bounded caches only.** `core.cache.TTLCache` has a size and a lifetime;
   `stale_for` keeps an expired answer only as a fallback for when the API is down.
5. **Big files go through disk.** The nightly backup copies the database to a temporary
   file and gzips it a piece at a time; a copy in memory is the database's whole size.
6. **Heavy scripts on the server** stream rows one at a time, open the database
   read-only and run under `nice`. A script that loaded every game at once once pushed
   the whole server into swap.

## Measurements (2026-12)

| What | Size or time |
|---|---|
| Bot after a fresh start | ~184 MB, no swap |
| Bot after 9 hours, before the API cache fix (#175) | 310 MB + 166 MB swap |
| Games pied data kept in memory | ~36 MB for ~11,300 games |
| One HenrikDev stored list, parsed | ~4 MB (1,329 games) |
| One player's all-time stats, all games at once | 185 MB peak, 29 s (with swap) |
| The same, 100 at a time in a thread (#176) | ~40 MB, 1.9 s |
| Counting every Games pied board | ~0.45 s for 11,664 games (in a thread) |
| `/valorant stats` totals, 1,329 games (now in a thread) | ~190 ms |
| Nightly backup, 253 MB database, through a temp file | 73 MB peak, 44 MB gzipped (was ~500 MB in memory) |
| `/valorant matchup` records kept in memory | ~7.5 MB for 23,466 player-games (47 players) |
| A matchup report, 5 players | ~3 ms |
| New saved games | ~800 a month |

Peak memory with the biggest history (1,329 games, all time, then Refresh): 213 MB, no
swap. Update this table when a change moves these numbers.

## Measuring on the server

The bot's memory now, its peak since start, and how much is in swap:

```bash
grep -E 'VmRSS|VmHWM|VmSwap' /proc/$(systemctl show -p MainPID --value butterbot)/status
free -m
```

Check before and after a change, and again after a few hours of use (caches fill up
slowly). To stress a command, run it for the player with the most saved games.
