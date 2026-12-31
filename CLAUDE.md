# CLAUDE.md

Guidance for Claude Code in this repository. The README covers what the bot does and how the
code is laid out; this file covers how to work on it.

## The project

- A Discord bot: discord.py slash commands and one SQLite database. Python 3.13.
- **This repository is public.** Never commit `.env`, database files (`*.db`, `*.db.gz`,
  `*.db-wal`, `*.db-shm`), backups, server addresses or keys.
- The live bot runs 24/7 on a Linux server (`deploy/README.md`). **Never start the bot
  locally while the server copy runs**: two copies answer every command twice and split the
  database.

## Secrets

- Don't read, print or write `.env` values, and don't ask for secrets in chat. The owner
  edits `.env` and copies it to the server themselves.

## Decisions

Before a new table, a cross-feature change, a new dependency or splitting a module, stop and
give the owner 2-3 options with tradeoffs and a recommendation; record the choice in
`docs/decisions/`. Decide everything else yourself.

## Writing code

- Each feature lives in `butterbot/features/<name>/`, split by job: `rules.py` (no Discord,
  no database; a `rules/` package of files by job once it's too big, like Valorant's), `repository.py` (SQL; writes go in `db.transaction()`), `service.py`,
  `views.py` (embeds and buttons, no SQL), and a thin `cog.py`. `core/` never imports a feature.
- Reuse what's in `core/` instead of writing it again. The list is in
  `.claude/rules/core-helpers.md`, which loads when you open a file under `butterbot/` or
  `tests/`; read it before writing feature code if it hasn't loaded.
- Keep commands fast: the bot answers everyone on one event loop, so work that
  goes through many saved games (a whole history, every player's games) must not run
  there while someone waits. Work it out in the background when the data changes (after
  the job that saved it, at startup) and keep the result, so a command or click only
  reads it, like Games pied (`ValorantService.pi_board`: counted again only when games
  are read or the players change). Work that must run during a command goes in
  `asyncio.to_thread`, reading rows a chunk at a time (`READ_CHUNK`) and keeping only
  what it needs, never every game at once (a 1,300-game history once took ~150 MB on a
  1 GB server). Don't cache big API answers a job reads once (`keep=False`). Sizes,
  measurements and how to measure on the server are in `docs/performance.md`.
- Screens (Components V2) and forms follow `.claude/rules/screens.md` (loads with `views.py`
  files), `docs/screens.md` (how to build one) and `docs/ui-style.md` (how it looks); read
  them before writing or changing a screen.
- A new feature service is built in `butterbot/services.py` (`build_services`), which
  `main.py` and the tests' `FakeBot` both use; `main.py` then sets it on the bot.
- Every write goes in `db.transaction()`, in core too, never a bare `execute` then `commit()`: the
  bot shares one connection, so a bare write leaves a transaction open that another task's
  `BEGIN` trips over (only `migrations.py`, which runs alone at startup, commits itself).
- A new table goes in `database/schema.sql` (`CREATE TABLE IF NOT EXISTS`); a new column on an
  existing table goes in `core/migrations.py`.
- Money only moves through `EconomyRepository.debit_wallet`/`credit_wallet` (or a method
  that calls `record`), each with a `ledger.Reason`, so the money ledger always adds up to
  every balance. Never `UPDATE users SET balance` or `bank_balance` anywhere else.
- Database conventions: Discord ids are `INTEGER`; times are UTC text written with
  `clock.to_db_time` (`2026-01-01 12:00:00`), except Valorant data, which keeps the API's
  own format; table names start with their feature when it isn't obvious
  (`valorant_players`). A renamed table goes in `RENAMED_TABLES`, a time format change in
  `ISO_TIME_COLUMNS`, a type change in `RETYPED_COLUMNS`. Rehearse a migration on a copy
  of the live database before deploying it.
- Times shown to players use Discord timestamps (`embeds.when`, `relative`, `clock`,
  `full`, `date`, `nightly`), so each reader sees their own time zone. They don't render in embed titles,
  footers, field names or menu options; never write "UTC" in player text.
- Adding, renaming or removing a command means updating the lists in
  `tests/test_cogs_load.py`.
- Errors a player sees go through `replies.refuse` (private) and say what to do next.
- The running version is `bot.version` (e.g. `'1.18.0'`), set once at startup from
  `CHANGELOG.md`; it's None on a branch under test. Show it from there, never re-read the file.
- Git runs only through `core/git.py` (`run`, `head_commit`, `branch_under_test`, ...).
  Startup posts that announce something (patch notes, "What changed") skip a branch under
  test, so a change is announced once, when it reaches `main`.

## Checks (all must pass before a commit)

Hooks in `.claude/settings.json` format each edited `.py` file and block a `git commit`
that fails these. The venv should be Python 3.13, like CI and the server (on Windows the
tools are in `.venv/Scripts/` instead of `.venv/bin/`).

```bash
.venv/bin/ruff check .
.venv/bin/ruff format .
.venv/bin/python -m pytest -q
```

Tests use a temporary database and the stand-ins in `tests/fakes.py`, never the real bot.
Command and button tests build the real cog on `FakeBot(db)` (the services `main.py`
builds) and call `cog.command.callback(cog, interaction, ...)`; anything that moves money
ends with `assert_books_balance(bot, *user_ids)`. See which lines a change leaves untested
with `.venv/bin/python -m pytest -q --cov=butterbot --cov-report=term-missing`.
`tests/test_architecture.py` checks the rules under "Writing code" (layers, SQL only in
repositories, money through the ledger, shared helpers, times, private errors). When it fails,
follow the rule; a real exception goes in that test's allowlist with its reason.

## Workflow

1. Work on a branch. Before opening the PR, review every feature thoroughly:
   - `/simplify` (reuse, duplication, code in the wrong layer), run inline;
   - `/code-review high` on the branch (bugs);
   - your own logic pass: read every changed file whole, tick off each thing the owner asked
     for, and walk the edge cases (empty and huge input, two clicks at once, a restart
     mid-way, Discord or API errors, a missing `.env` value, other servers).

   Verify each finding, fix the real ones, run the checks again, and list what the review
   found and fixed in the PR body.
   When the change introduces a convention (a new shared helper, a "never do X"), add it to
   CLAUDE.md (or the matching `.claude/rules/` file) and a check for it to
   `tests/test_architecture.py`, so later code can't drift.
   When players will notice the change, add a version at the top of `CHANGELOG.md` (minor
   bump for anything new or changed, patch bump for fixes only; see the file's header): the
   first start on `main` after the merge posts it to every patch notes channel, so write it
   for players. Internal work (tests, refactors, deploy) gets no entry and no version.
   A PR that finishes a slice from `PLAN.md` also ticks it off there (moves it to Done with
   its PR number). A PR that adds or changes a scheduled job updates README's "Scheduled
   jobs" table. Then open the PR.
2. "Test on server": follow `/test-on-server`.
3. **Merge only when the owner says "merge"**: follow `/merge`.
4. After merging: follow `/post-merge`.
5. Changing `deploy/*.service` or `*.timer` needs the units reinstalled on the server (the
   `sed`/`tee` loop in `deploy/setup.sh`, then `sudo systemctl daemon-reload`).
6. A PR built on another branch (stacked): follow `/stacked-pr`.
7. Fix a player's account with `/player` (logged, undoable, written to the ledger), not by
   editing the database. To read the database on the server, open it read-only:
   `sqlite3.connect("file:database/database.db?mode=ro", uri=True)`.

## Gotchas

- Anchor `.gitignore` folder patterns (`/backups/`): a bare `backups/` also hides
  `butterbot/features/backups/`, and ruff then skips those files too.
- Working from Windows (the main machine is Linux): read `docs/windows.md` first.

## Before suggesting "next steps"

Read `PLAN.md` first: its "Up next" list is the agreed order of slices. Then read
`git log --first-parent origin/main`: an older plan may already be done. Then check each idea
against the code itself (grep for it), and say which ones you checked: a plan, memory or PR
title can be stale in either direction.
