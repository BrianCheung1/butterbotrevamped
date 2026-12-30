# 0006: Every panel greys out when the bot stops

Partly replaced by 0015: the command leaderboards, `/help` and `/patchnotes` last.

## Context

Owned panels (`views.Owned`: `OwnedView`, `OwnedLayout`, `PaginatedView`) live in memory.
They greyed out on their own timer (2 to 15 minutes), but a restart (every deploy) just
dropped them: their buttons still looked usable and answered "This interaction failed".
The owner asked for `/valorant stats` and `/valorant mmr` to last until a restart instead
of 5 minutes, which made the restart case matter more.

## Options

1. **Bot-wide:** one list of open panels (`core.views.PANELS`). `main.py` greys them all
   out first thing when the bot stops (12 seconds at most; systemd allows 20). Panels with no timer last until
   then, at most `PANEL_LIMIT` (50) across features: past that the least recently used greys
   out. When the command's token has run out (15 minutes), the edit goes through the
   channel as the bot. Costs a few seconds of edits at shutdown; panels in DMs or servers
   the bot isn't in can't be edited after 15 minutes.
2. **Valorant only:** the same list, only for those two screens. Smallest change; every
   other panel still goes dead on a restart.
3. **Leave restarts alone:** keep the timers; dead buttons after a deploy.

## Choice

Option 1 (owner, 2026-12-16). Not covered: views that aren't `Owned` (the lottery public
panel and the daily leaderboards already survive restarts; the heist lobby, emote approval
and the title and equip pickers still go dead).

Timers (owner, same day): public panels you only look through (`/help`, the stats
screens, `/patchnotes`, `/bot-stats`, `/emote delete`, paged lists) get `UNTIL_RESTART`.
Games, bets, `/bank`, `/shop`, the heist lobby, emote approvals, forms and private panels
keep their timers: time is part of a game's rules, `/bank` and `/shop` move money using
balances and prices read when they opened, and a private message can only be edited for
15 minutes. Memory stays flat however long the bot runs: timed panels end,
and at most 50 untimed ones are held (about 1 MB for a big stats screen, a few KB for
most; the bot used 88 MB of the server's 952 MB when this was decided).

Shutdown greying edits a panel older than 15 minutes through its channel straight
away (the token is gone), and those edits share Discord's limit of about 5 per 5
seconds per channel: a channel with dozens of old panels may not finish in time. The
log says how many were left.

## Why

Dead buttons came from every panel, so the fix belongs in the shared base. Revisit if
shutdowns get slow (many open panels) or Discord rate-limits the edits.
