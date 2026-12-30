# 0015: Command leaderboards, /help and /patchnotes keep working after a restart

Changes part of 0006: these screens no longer grey out when the bot stops.

## Context

Decision 0006 greys out every open panel when the bot stops. That only works on a clean
stop: after a crash, every panel still looks usable and answers "This interaction
failed". Deploys restart the bot often, so a leaderboard or `/help` someone keeps in a
channel goes grey within hours. The nightly leaderboard posts already last for good
(`pagination.lasting`): each button's custom_id says what page to draw, and a click
draws it fresh.

discord.py runs both a live view's item and any registered dynamic item that matches a
click, so a screen can't be live in memory and lasting at once: a lasting screen keeps
nothing in memory and draws everything from the custom_id.

## Options

1. **A shared core helper for owned lasting screens** (`core.lasting`): the custom_id
   holds the screen's key, its owner and a short state ("pi.t.fb.2"); a click checks
   the owner, then draws the state again from the database. Each screen becomes a
   function from state to a `layout.Post`. Old posts keep working through restarts,
   crashes and deploys; nothing is held in memory, so they leave `PANEL_LIMIT`. Each
   click reads the database again (leaderboards are small; Games pied is already kept
   in memory by the service).
2. **Anyone can press them**, like the nightly posts (reuse `pagination.lasting`
   as is). Less code, but a public screen someone else opened could be turned under
   them, and `/leaderboard`'s "Your rank" would no longer mean the one who asked.
3. **Leave them greying out on restart** (0006 as is). Crashes still leave dead buttons.

## Choice

Option 1 (owner, 2026-12-30), for `/leaderboard`, `/valorant leaderboard`,
`/tft leaderboard`, `/help` and `/patchnotes`. Only the person who ran the command can
press them, as before. The stats screens (`/stats`, `/valorant stats`, `/tft stats`,
`/valorant mmr`) stay until restart: they hold loaded games that would be read again on
every click. The emote approval is its own change.

## Why

These are the screens people keep around, and each draws from data the bot already has
in the database, so drawing again per click is cheap and always shows the latest. Revisit
if a screen's state stops fitting in a custom_id (100 characters) or a click gets slow.
