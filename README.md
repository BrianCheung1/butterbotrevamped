# ButterBot Revamped

A Discord bot with an economy and casino games, Valorant and TFT stats, a shared movie list per server,
and server tools (announcement channels, moderation, logs).
It runs on discord.py slash commands with a single SQLite database.

[👉 Invite the bot](https://discord.com/oauth2/authorize?client_id=734971561878093844&scope=bot+applications.commands&permissions=8)

---

## Commands

| Area | Commands |
|---|---|
| 💰 Economy | `/balance`, `/bank` (one panel to deposit and withdraw), `/daily`, `/give` |
| 🎲 Gambling | `/roll`, `/slots`, `/blackjack`, `/heist` |
| 🎟️ Lottery | `/lottery` (a nightly jackpot; one free ticket with each `/daily`) |
| ⛏️ Work | `/mine`, `/fish`, `/shop`, `/equip` (tools and your title) |
| 🕵️ Steal | `/steal` (rob a player, or see the odds and who you can rob) |
| 📊 Stats | `/stats`, `/leaderboard` |
| 🎯 Valorant | `/valorant stats`, `/valorant mmr`, `/valorant leaderboard` |
| 🎯 Bets | `/bet list` (the bets going on in the server, each with a link to its card, privately), `/bet start` (a form: your question, 2-5 choices and the minutes betting stays open; anyone bets from the card, the opener too; whoever opened it, or a mod, adds time, ends betting, posts the result or cancels it, if they have no money on it; the card follows the chat down until the result is in, and is sent again at the bottom when betting closes and when the result is in) |
| 🔗 Riot account | `/link` (Valorant and TFT then show yours by default) |
| 🧩 TFT | `/tft stats` (placements, your comps and units, the best comp, and every game's board), `/tft leaderboard` |
| 🎵 Music | `/play` (a song name to pick from SoundCloud's results, or YouTube's when SoundCloud has none; or a SoundCloud or YouTube link), `/music` (the player panel: pause, skip, stop, volume, queue) |
| 🎬 Movies | `/movies` (anyone posts their own board of the server's list: anyone adds and rates movies 1-10 with an optional comment and marks one Now watching, whoever added one or a mod marks it watched, Add a movie, Pick for tonight; each section pages 5 at a time with its own menu; your board turns its pages, someone else's opens your own copy) |
| 😀 Emotes | `/emote copy` (moderators approve), `/emote delete` (Manage Emojis) |
| 🔇 Moderation | `/mute`, `/unmute` (mods; only shown to members with Timeout Members) |
| ⚙️ Server settings | `/settings notifications` (mods): an overview of what the bot posts where, with a page to set up each notification |
| 🛠️ Patch notes | `/patchnotes` |
| 🧰 Info | `/help` (marks mod-only commands), `/ping`, `/invite` |

"Mods" means members with the **Timeout Members** permission; the bot owner counts as one everywhere.

Owner tools are registered only in the development server (`DEV_GUILD_ID`), hidden from
non-administrators and refused for anyone but the owner: `/reload`, `/sync`, `/restart`,
`/error-test`, `/backup`, `/bot-stats`, `/player`, `/welcome`, and the leaderboard
clean-ups `/valorant-remove` and `/tft-remove` (each a checklist of the board's players).
The bot owner is whoever owns the app in the
Discord Developer Portal (for a team app, its admins and developers), plus the account in
`OWNER_ID` if it's set.

### Scheduled jobs

| When | Job | Posts to |
|---|---|---|
| Midnight UTC | Bank interest (0.5% a day, at most $50,000, up to each account's bank cap), then the nightly economy snapshot and pruning ledger rows older than 90 days | Interest channel |
| Midnight UTC | Economy leaderboards (one post with a board menu) | Leaderboard channel |
| Midnight UTC | Valorant leaderboard | Leaderboard channel |
| Midnight UTC | TFT leaderboard (skipped while nobody is ranked) | Leaderboard channel |
| Just after midnight UTC | Lottery draw (also holds draws missed while offline), then pruning activity older than 7 days | Leaderboard channel, and DMs to winners |
| 04:45, 10:45, 16:45, 22:45 UTC | Database backup, checked and gzipped | Backups channel (owner only) |
| Every 6 hours | Refresh stored Valorant ranks | — |
| Every 6 hours | Refresh stored TFT ranks | — |
| Every 5 minutes | Valorant "Download games": leaderboard players' unsaved games in full, newest first (their match lists read every 6 hours, a new player's on the next run), then Games pied counted again in the background | — |
| Every 2 minutes, until done | Valorant "Upgrade saved games": old saved games downloaded again for their round data | — |
| 10:00 UTC (and on first start) | TFT unit, item and trait names from Community Dragon | — |
| Daily (and on startup) | Forget saved messages older than 30 days | — |
| Hourly | DM reminders before a `/daily` streak runs out | DMs |
| Every 2 minutes | Bets: a closed bet's card is sent again at the bottom of the chat if its own timer missed it; a bet nobody settled within 6 hours is given back (its card sent again) | The bet's card |
| Hourly | Close emoji requests nobody answered within a day | The request, and a DM to whoever asked |
| Every 5 minutes | Heartbeat, so time the bot is offline doesn't count against streaks or draws | — |
| Every 15 seconds | The song timer on each music player that's playing | Its player panel |
| Every 3 minutes | The next status line under the bot's name: `/help`, server count, tonight's jackpot, version | — |
| Every 5 seconds | Errors the bot logged, grouped | Error log channel (owner only) |
| On startup | A start/restart/crash report, with the PRs merged since the last start | Crash log channel (owner only) |
| On startup (on `main`) | Announce each new `CHANGELOG.md` version | Patch notes channel |

Mods choose those channels in `/settings notifications`; only the bot owner sees the owner-only kinds.
Times shown to players are Discord timestamps, so everyone sees their own time zone.
Every scheduled job is wrapped in `@keep_running`, so one failure is logged and the job
runs again next time.

---

## Running your own copy

You need **Python 3.13**.

1. Clone the repository and create a virtual environment:
   ```bash
   git clone https://github.com/BrianCheung1/butterbotrevamped.git
   cd butterbotrevamped
   py -3.13 -m venv .venv            # Windows
   .venv\Scripts\activate
   # python3.13 -m venv .venv        # Linux / macOS
   # source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and fill it in (see below).
3. Start the bot: `python main.py`. On Windows you can also double-click `run.bat`.

Slash commands sync with Discord at startup, only when they changed (`core/command_sync.py`);
`/sync` forces it.

The database (`database/database.db`) is created on first start from `database/schema.sql`.
The schema is safe to re-run, so it is applied on every start, followed by the column
changes in `core/migrations.py`.

Only run one copy of the bot per token: two copies answer every command twice and split
the database. The live bot runs 24/7 on a server; see [deploy/README.md](deploy/README.md).

### Environment variables (`.env`)

| Variable | Needed for |
|---|---|
| `TOKEN` | **Required.** The bot token from the Discord Developer Portal. |
| `DEV_GUILD_ID` | **Required.** The server where the owner tools are registered. The bot won't start without it. |
| `OWNER_ID` | A Discord user ID that's also a bot owner, beside the app's owner in the Developer Portal. Set it when you use the bot from a different account than the one that owns the app. |
| `VAL_KEY` | `/valorant` — a [HenrikDev](https://docs.henrikdev.xyz) API key. The bot sends at most 45 requests a minute; set `VAL_RATE_LIMIT` if your key allows a different number. |
| `RIOT_KEY` | `/tft` — a Riot personal API key from the [Riot Developer Portal](https://developer.riotgames.com/). It allows 20 requests a second and 100 every 2 minutes, and the bot stays under that. |
| `YOUTUBE_COOKIES` | `/play` — the full path to a cookies file from a spare YouTube account, kept outside the repo folder ([how to export one](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies)). Without it YouTube often refuses servers with "Sign in to confirm you're not a bot". Use a spare account: YouTube can ban it. |
| `OMDBAPI_KEY` | Add a movie on `/movies` — an [OMDb](https://www.omdbapi.com/apikey.aspx) key. The free tier allows 1,000 requests a day. |
| `DISCORD_CLIENT_SECRET` | The Activity (decision 0019) — the app's client secret (Developer Portal → OAuth2). Without it the Activity's page isn't served. |
| `ACTIVITY_PORT` | The Activity's local port (default 8086); Tailscale Funnel forwards to it ([deploy/README.md](deploy/README.md#6-the-activity)). |

If an optional key is missing, the bot still starts; that command replies that it isn't set up.

---

## Project layout

```
main.py                  MyBot: opens the database, builds the services, loads every feature
run.bat                  Windows launcher (uses .venv)
database/schema.sql      Every table; the .db file is created next to it (git-ignored)
butterbot/
  core/                  Shared by all features; never imports a feature
  features/<feature>/    One folder per feature (see below)
tests/                   pytest, mirroring butterbot/features/
```

### `butterbot/core/`

| Module | What it does |
|---|---|
| `database.py` | `DatabaseManager`: the one SQLite connection. `transaction()` queues writers behind a lock and can be nested; also creates user rows. |
| `embeds.py` | The house style: `Color`, `Icon`, `success` / `failure` / `warning` / `info` / `error_embed`, money formats such as `money`, `money_short` and `signed`, and times in each reader's own time zone (`when`, `relative`, `clock`, `date`, `nightly`). |
| `replies.py` | `refuse(interaction, message)`: an error only the user sees, even after a public "thinking…" message (`send_private` for any other embed). |
| `views.py` | `OwnedView`: the base for buttons and menus that belong to one person ("these buttons aren't yours", disable on timeout). |
| `pagination.py` | `PaginatedView`: First/Previous/Next/Last pages for any list; `page_buttons()` for a Previous/Next pair inside a view with tabs or a picker. |
| `layout.py` | Components V2 screens (decision 0005): `OwnedLayout`, `PagedList`, `Still`, `LastingLayout`, the `card`/`top`/`section`/`row` builders, tabs as `Page`s, and private panels that replace the owner's last one (decision 0013). |
| `notice.py` | `Notice`: a one-line success/failure result shown at the top of a panel. |
| `checklist.py` | `RemoveChecklist`: tick saved entries in menus, then Remove (`/valorant-remove`, `/tft-remove`). |
| `places.py` | Leaderboard places, where equal scores share one (1, 1, 2). |
| `cooldown.py` | One shared cooldown per thing looked up, for Refresh buttons on rate-limited APIs. |
| `lookup.py` | Finds a saved channel or thread by id, reopening an archived thread before a post. |
| `app_emojis.py` | The bot's own emojis, uploaded from a feature's image folder at startup (decision 0008). |
| `activity.py` | What's running now (command, click, job) and who started it, for the error log's cards. |
| `cache.py` | `TTLCache`: a size-limited in-memory cache with a lifetime per entry (API responses); with `stale_for`, an expired answer is kept a while as a fallback when the API is down. `keep`/`kept` save a cache to `database/cache/*.json` so it survives a restart. |
| `checks.py` | `is_owner`, `is_owner_or_mod_check`, and `@owner_command` (owner only, dev server only, hidden). |
| `extensions.py` | Finds every `butterbot/features/*/cog.py` for startup and `/reload`. |
| `command_sync.py` | Syncs slash commands at startup when their definitions changed. |
| `migrations.py` | Changes `schema.sql` can't express: added, dropped and retyped columns, renamed tables (run before the schema) and time-format fixes. Safe to run on every start. |
| `scheduling.py` | `@keep_running`: a `tasks.loop` job that logs its error instead of stopping for good. `start_jobs`: starts a cog's jobs, only on a logged-in bot (not in tests). |
| `uptime.py` | A heartbeat, clean-stop and downtime record, so cooldowns and streaks don't count time the bot was offline, and a restart can be told from a crash. |
| `crash.py` | Saves a crash's traceback so the next start can report it. |
| `changelog.py` | Reads `CHANGELOG.md`: the released version (`bot.version`) and each version's notes. |
| `git.py` | Facts about the running checkout (commit, branch under test); the only place git runs. |
| `clock.py` | UTC time helpers that match SQLite's timestamp format. |
| `logger.py` | `setup_logger(name)`: coloured console output plus `discord.log`. |

### A feature folder

Each feature splits its code by job. A small feature only has some of these files.

| File | Holds | Rule of thumb |
|---|---|---|
| `rules.py` | Game rules, limits and calculations as plain functions and dataclasses | No Discord and no database, so it's easy to test |
| `repository.py` | The SQL for this feature's tables | Writes go through `db.transaction()` |
| `service.py` | Steps that span several repository calls or check rules, e.g. "take the bet, play, pay out" | No Discord objects |
| `errors.py` | Exceptions the service raises and the cog turns into a reply | |
| `views.py` | Embeds, buttons, dropdowns and pagers | Builds messages; no SQL |
| `cog.py` | Slash commands, listeners and scheduled loops; ends with `async def setup(bot)` | Thin: read input, call the service, send a view |
| `api.py` | Clients for outside services, with caching and rate limits | |

Services that several features share (economy, gambling, work, steal, heist, lottery, stats,
patch notes, channels, message logs) are built once in `MyBot._init_services()` and live on the bot,
e.g. `bot.economy` or `bot.channels`.
Features that need nothing shared (movies, valorant, tft, player) build their own in the cog.

### The features

| Feature | Files | What it covers |
|---|---|---|
| `admin` | `botstats`, `repository`, `events`, `cog` | Owner tools (reload, sync, restart, error-test, `/bot-stats`). `events.py` logs every command and turns errors into a reply; `repository.py` keeps the all-time command counts and database totals `/bot-stats` shows. |
| `channels` | `rules`, `repository`, `service`, `examples`, `cog` | `/settings notifications`: which channel gets each kind of post, with a permission check and an example of each. `ChannelService.broadcast` posts to every server that set one. |
| `economy` | `rules`, `repository`, `service`, `titles`, `hints`, `errors`, `views`, `cog` | Wallet, bank panel and upgrades, daily streaks, `/give`, titles and interest. Every money change goes through `EconomyRepository.debit_wallet` / `credit_wallet` with a reason from `ledger.py`, and is written to the money ledger (kept 90 days); a snapshot of the totals is saved each night. `hints.py` turns refusals into "what to do next" replies. |
| `gambling` | `rules`, `blackjack`, `repository`, `service`, `views`, `cog` | Roll, slots, blackjack (standard casino rules) and game records. Bets are held in `open_bets` and refunded if the bot stops mid-game. |
| `activity` | `rules`, `service`, `web`, `cog`, `static/` | The Discord Activity (decision 0019): a page that opens inside Discord, served on 127.0.0.1 and reached through Tailscale Funnel. It signs in through Discord (`/api/token` trades the code with the client secret) and shows the daily games and who else has it open. `static/discord-sdk.js` comes from `tools/discord_sdk.sh`. Finished daily games post a result card with a Play button in the channel. |
| `dailygames` | `rules`, `blackjack_run`, `repository`, `service`, `views` | The Activity's daily games (decision 0020), no commands of their own: today's blackjack run (5 hands from 1,000 chips, the same deal for everyone, made from a secret seed; moves saved in `activity_scores` and replayed), the Today and This week boards per server, and the result card. |
| `bets` | `rules`, `repository`, `service`, `views`, `cog` | Pool bets on anyone's question (decision 0017): stakes in `bet_stakes`, the opener (or a mod) picks the winner with the card's Pick winner button once betting ends and confirms it (Manage bet ends betting or cancels), and it pays out once. Anyone may bet, the opener too, but no one with money on a bet manages or settles it. |
| `heist` | `rules`, `repository`, `service`, `errors`, `views`, `cog` | A 60-second window to join, then everyone rolls. |
| `lottery` | `rules`, `repository`, `service`, `views`, `cog` | Tickets, the growing jackpot, the nightly draw and a live public panel. |
| `work` | `catalog`, `rules`, `shop`, `repository`, `service`, `errors`, `views`, `cog` | Mining and fishing, levels, the shop and equipping. `catalog.py` holds the items, prices and loot tables; `shop.py` is the `/shop` screen (kept out of `views.py` for size). |
| `steal` | `rules`, `repository`, `service`, `errors`, `views`, `cog` | Stealing from other players: odds, take, cooldowns and a minimum balance (tuning at the top of `rules.py`); the `/steal` panel in `views.py`. |
| `stats` | `repository`, `views`, `cog` | `/stats`, `/leaderboard` and the daily leaderboard post. |
| `valorant` | `rules` (`ranks`, `mmr`, `matches`, `games`), `rounds` (π, 4/20s, goose eggs, openers, MVPs, bottom frags and shot %), `api`, `repository`, `service`, `views`, `breakdowns`, `icons`, `chart`, `emojis/`, `cog` | HenrikDev lookups with a rate limiter, every stored match, stats by period, rank refresh and leaderboard. |
| `tft` | `rules`, `api`, `names`, `repository`, `service`, `views`, `breakdowns`, `icons`, `emojis/`, `cog` | Riot TFT lookups, saved games, comps and units, the 6-hour rank refresh and leaderboard; unit, item and trait names from Community Dragon. |
| `riot` | `rules`, `repository`, `service`, `accounts`, `views`, `cog` | `/link`: a Riot account per Discord user, which Valorant and TFT show when the name is left out (decision 0010). |
| `music` | `rules`, `api`, `player`, `views`, `cog` | `/play` and `/music`: songs from SoundCloud (YouTube second, as it blocks the server) through yt-dlp and ffmpeg (decision 0014), a private `SongPicker` of search results, one `Player` per server with its queue and voice connection, and the public player panel. |
| `movies` | `api`, `repository`, `views`, `cog` | `/movies`: each server's watch list with ratings 1-10 and watched dates, private movie cards, OMDb search (titles or IMDb links) and Pick for tonight (decision 0012). |
| `patchnotes` | `rules`, `repository`, `service`, `views`, `cog` | Announces each new `CHANGELOG.md` version once, from `main`, and pages through them in `/patchnotes`. |
| `player` | `rules`, `repository`, `service`, `views`, `cog` | `/player`: the owner's view of one player (record, money ledger, stats) and fixes that are logged and can be undone. |
| `emotes` | `rules`, `repository`, `views`, `cog` | Copy an emote from another server after a moderator approves (requests kept in `emote_requests`, decision 0016); delete one from a picker. |
| `moderation` | `rules`, `cog` | Timeouts, refused for members at or above the moderator's top role. |
| `logs` | `repository`, `cache`, `views`, `cog` | Logs messages to the log file and member, role and message changes to the mod-log channel. Only messages with attachments or stickers are kept in the database, for 30 days. |
| `errorlog` | `report`, `cog` | Posts logged errors to the error log, and starts, crashes and reconnects (with what changed since the last start) to the crash log. |
| `backups` | `rules`, `repository`, `views`, `cog` | The nightly database copy posted to the Backups channel, and `/backup`. |
| `info` | `help`, `rules`, `cog` | `/help` builds its pages from the loaded commands; `/ping` and `/invite`; the rotating status under the bot's name. |

### Adding a feature

1. Create `butterbot/features/<name>/` with an empty `__init__.py` and a `cog.py` that ends with:
   ```python
   async def setup(bot) -> None:
       await bot.add_cog(MyFeature(bot))
   ```
   It is picked up automatically at the next start.
2. Put the rules in `rules.py` and the SQL in `repository.py`. Add any new table to `database/schema.sql` with `CREATE TABLE IF NOT EXISTS`, and a new column on an existing table to `core/migrations.py`.
3. Add tests under `tests/<name>/`, and add the new command names to `tests/test_cogs_load.py`. `tests/fakes.py` has stand-ins for users, channels and interactions.
4. Mod-only commands use `@app_commands.check(is_owner_or_mod_check)` (`/help` tags them); owner tools use `@owner_command`.

---

## Development

With the venv active (`source .venv/bin/activate`; Python 3.13, like CI and the server):

```bash
pip install -r requirements-dev.txt
ruff format .
ruff check .
pytest
```

- Tests run against a temporary database (`tests/conftest.py`), never the real one.
- `tests/test_cogs_load.py` loads every feature and compares the full list of slash commands,
  so a cog that fails to load or a lost command fails the run.

### Pull requests and patch notes

Work happens on a branch and is merged into `main` through a pull request.
If players will notice the change, the PR adds a version at the top of
[`CHANGELOG.md`](CHANGELOG.md):

```markdown
## 1.18.0 - 2026-12-12

### New
- 🎬 `/movies` shows each movie's poster and IMDb rating.
```

The minor number goes up for anything new or changed, the patch number for fix-only releases.
The first time the bot starts on `main` with a version it hasn't announced, it posts it to every
server's patch-notes channel; `/patchnotes` pages through every version. Internal changes get
no entry, and a branch being tested on the server announces nothing.

The full flow for a change (checks, testing on the server, merging, deploying) is in
[CLAUDE.md](CLAUDE.md#workflow), with its steps as Claude Code commands in
[`.claude/commands/`](.claude/commands/).

More docs: [`docs/screens.md`](docs/screens.md) (building a screen),
[`docs/ui-style.md`](docs/ui-style.md) (how screens look),
[`docs/performance.md`](docs/performance.md) (memory and speed on the 1 GB server),
[`docs/decisions/`](docs/decisions/) (why things are the way they are) and
[`PLAN.md`](PLAN.md) (what's next).

## License

[MIT](LICENSE)
