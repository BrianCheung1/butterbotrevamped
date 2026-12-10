# ButterBot Revamped

A Discord bot with an economy and casino games, Valorant stats, a shared movie list per server,
and server tools (announcement channels, moderation, logs).
It runs on discord.py slash commands with a single SQLite database.

[👉 Invite the bot](https://discord.com/oauth2/authorize?client_id=734971561878093844&scope=bot+applications.commands&permissions=8)

---

## Commands

| Area | Commands |
|---|---|
| 💰 Economy | `/balance`, `/bank balance`, `/bank deposit`, `/bank withdraw`, `/daily`, `/give` |
| 🎰 Gambling | `/roll`, `/slots`, `/blackjack`, `/heist` |
| ⛏️ Work | `/mine`, `/fish`, `/shop`, `/equip` |
| 🦹 Steal | `/steal user`, `/steal status` |
| 📊 Stats | `/stats`, `/leaderboard` |
| 🎯 Valorant | `/valorant stats`, `/valorant mmr`, `/valorant leaderboard` |
| 🍿 Movies | `/movie add`, `/movie list`, `/movie remove` |
| 😀 Emotes | `/emote steal` (moderators approve), `/emote delete` |
| 🔨 Moderation | `/mute`, `/unmute` |
| ⚙️ Server setup | `/channel set`, `/channel remove`, `/channel list` |
| 📝 Patch notes | `/patchnote view` |
| ℹ️ Info | `/help`, `/ping`, `/invite`, `/bot-stats` |

Owner and moderator commands are registered only in the development server (`DEV_GUILD_ID`):
`/load`, `/unload`, `/reload`, `/reload_dev`, `/sync`, `/unsync`, `/shutdown`,
`/set-balance`, `/patchnote-check`, `/valorant-remove`, `/valorant-bulk-remove`.

### Scheduled jobs

| When | Job | Posts to |
|---|---|---|
| Midnight UTC | Bank interest (stops at each account's bank cap) | Interest channel |
| Midnight UTC | Economy leaderboards | Leaderboard channel |
| Midnight UTC | Valorant leaderboard | Leaderboard channel |
| Every 6 hours | Refresh stored Valorant ranks | — |
| Hourly | DM reminders before a `/daily` streak runs out | DMs |
| On startup | Draft patch notes from newly merged pull requests | Owner reviews, then the patch-notes channel |

Server admins choose those channels with `/channel set`.

---

## Running your own copy

You need **Python 3.13**.

1. Clone the repository and create a virtual environment:
   ```bash
   git clone https://github.com/BrianCheung1/butterbotrevamped.git
   cd butterbotrevamped
   py -3.13 -m venv .venv
   .venv\Scripts\activate          # Windows
   # source .venv/bin/activate     # macOS / Linux
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and fill it in (see below).
3. Start the bot: `python main.py`. On Windows you can also double-click `run.bat`.
4. In the development server, run `/sync` once so Discord registers the slash commands.

The database (`database/database.db`) is created on first start from `database/schema.sql`.
The schema is safe to re-run, so it is applied on every start.

### Environment variables (`.env`)

| Variable | Needed for |
|---|---|
| `TOKEN` | **Required.** The bot token from the Discord Developer Portal. |
| `OWNER_ID` | **Required.** Your Discord user ID; owner-only commands check it. |
| `DEV_GUILD_ID` | **Required.** The server where the owner and dev commands are registered. |
| `INVITE_LINK` | `/invite` |
| `VAL_KEY` | `/valorant` — a [HenrikDev](https://docs.henrikdev.xyz) API key. The Basic key allows 30 requests a minute, and the bot stays under that. |
| `OMDBAPI_KEY` | `/movie add` — an [OMDb](https://www.omdbapi.com/apikey.aspx) key. The free tier allows 1,000 requests a day. |
| `GITHUB_TOKEN`, `GITHUB_REPO` | Patch-note drafts. `GITHUB_REPO` (`owner/repo`) defaults to the git `origin` remote. The token is optional for a public repository. |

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
| `embeds.py` | The house style: `Color`, `Icon`, `success` / `failure` / `warning` / `info` / `error_embed`, and money formats such as `money`, `money_short` and `signed`. |
| `pagination.py` | `PaginatedView`: Previous/Next pages for any list. |
| `cache.py` | `TTLCache`: a size-limited in-memory cache with a lifetime per entry (API responses). |
| `checks.py` | `is_owner`, and `is_owner_or_mod_check` for slash commands. |
| `extensions.py` | Finds every `butterbot/features/*/cog.py` for startup and `/reload`. |
| `uptime.py` | A heartbeat and downtime record, so cooldowns and streaks don't count time the bot was offline. |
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

Services that several features share (economy, gambling, work, steal, heist, stats, patch notes,
channels, message logs) are built once in `MyBot._init_services()` and live on the bot,
e.g. `bot.economy` or `bot.channels`.
Features that need nothing shared (movies, valorant) build their own in the cog.

### The features

| Feature | Files | What it covers |
|---|---|---|
| `admin` | `cog`, `events` | Dev-server commands (load, reload, sync, shutdown). `events.py` logs every command and turns errors into a reply. |
| `channels` | `rules`, `repository`, `service`, `cog` | Which channel gets interest, patch notes, leaderboards and mod logs. `ChannelService.broadcast` posts to every server that set one. |
| `economy` | `rules`, `repository`, `service`, `buffs`, `errors`, `views`, `cog` | Wallet, bank, daily streaks, `/give`, interest and the bank cap. Every money change goes through `EconomyService`. |
| `gambling` | `rules`, `blackjack`, `repository`, `service`, `views`, `cog` | Roll, slots, blackjack. Bets are held in `open_bets` and refunded if the bot stops mid-game. |
| `heist` | `rules`, `repository`, `service`, `errors`, `views`, `cog` | A 60-second window to join, then everyone rolls. |
| `work` | `catalog`, `rules`, `repository`, `service`, `errors`, `views`, `cog` | Mining and fishing, the tool shop and equipping. `catalog.py` holds the item and loot tables. |
| `steal` | `config`, `rules`, `repository`, `service`, `errors`, `views`, `cog` | Stealing from other players: odds, theft tiers, cooldowns and a minimum balance. |
| `stats` | `repository`, `views`, `cog` | `/stats`, `/leaderboard` and the daily leaderboard post. |
| `valorant` | `rules`, `api`, `repository`, `service`, `views`, `cog` | HenrikDev lookups with a rate limiter, stored players, rank refresh and leaderboard. |
| `movies` | `api`, `repository`, `views`, `cog` | OMDb search, a picker to save a movie, and each server's list. |
| `patchnotes` | `rules`, `github`, `repository`, `service`, `views`, `cog` | Drafts notes from merged PRs' `## Patch notes` sections; the owner approves and it's announced. |
| `emotes` | `rules`, `views`, `cog` | Copy an emote from another server after a moderator approves. |
| `moderation` | `rules`, `cog` | Timeouts. |
| `logs` | `repository`, `cache`, `views`, `cog` | Logs messages to the log file and member, role and message changes to the mod-log channel. Only messages with attachments or stickers are kept in the database. |
| `info` | `help`, `cog` | `/help` builds its pages from the loaded commands. |

### Adding a feature

1. Create `butterbot/features/<name>/` with an empty `__init__.py` and a `cog.py` that ends with:
   ```python
   async def setup(bot) -> None:
       await bot.add_cog(MyFeature(bot))
   ```
   It is picked up automatically at the next start, or with `/load <name>`.
2. Put the rules in `rules.py` and the SQL in `repository.py`. Add any new table to `database/schema.sql` with `CREATE TABLE IF NOT EXISTS`.
3. Add tests under `tests/<name>/`, and add the new command names to `tests/test_cogs_load.py`.
4. Run `/sync` in the dev server so Discord sees the new commands.

---

## Development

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
If players should hear about the change, add a section to the PR description:

```markdown
## Patch notes
- /movie add now shows the poster and IMDb rating.
```

When the bot next starts on code that includes the merged PR, it drafts a patch note from these
lines. The owner reviews the draft, then posts it to every server's patch-notes channel.
PRs without the section are skipped.

## License

[MIT](LICENSE)
