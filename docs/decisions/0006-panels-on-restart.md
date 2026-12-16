# 0006: Every panel greys out when the bot stops

## Context

Owned panels (`views.Owned`: `OwnedView`, `OwnedLayout`, `PaginatedView`) live in memory.
They greyed out on their own timer (2 to 15 minutes), but a restart (every deploy) just
dropped them: their buttons still looked usable and answered "This interaction failed".
The owner asked for `/valorant stats` and `/valorant mmr` to last until a restart instead
of 5 minutes, which made the restart case matter more.

## Options

1. **Bot-wide:** one list of open panels (`core.views.PANELS`). `main.py` greys them all
   out first thing when the bot stops (5 seconds at most). Panels with no timer last until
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

## Why

Dead buttons came from every panel, so the fix belongs in the shared base. Revisit if
shutdowns get slow (many open panels) or Discord rate-limits the edits.
