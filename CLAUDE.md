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
- Reuse what's in `core/` instead of writing it again:
  - `embeds.*` for every reply (`success`, `failure`, `make`, money formats); `embeds.plural(n,
    word)` for a count ("3 tickets", never "ticket(s)") and `embeds.record(w, l, d)` for a
    win/loss record ("5W-3L", "-1D" only with draws); `embeds.pill(text)` for a value
    in a grey box and `embeds.table(rows, right, colors)` for lined-up columns in a code
    block (colours show on desktop only, so never carry meaning alone); `embeds.icon_rows(rows, icons, right)` for
    the same with an icon in front of each row (agents' faces), and `embeds.board_rows` for a
    rank leaderboard's rows (short rank in the box, the full name#tag after it, never cut). Keep both out of the row
    beside a thumbnail (`layout.is_table`)
  - `OwnedView` for buttons and menus that belong to one person; `PaginatedView` for pages
    (`page_buttons()` when the view rebuilds its own items); `tab_button` for every tab
    (open tab blue and not pressable, the rest grey)
  - `pagination.lasting(bot, key, render)` in `cog_load` (and `forget(key)` in
    `cog_unload`) for a post meant to stay usable (the nightly leaderboards): its
    `LastingChoice` menu and `lasting_nav` Previous/Next never time out and survive
    restarts, and each click draws the page fresh. `render` returns a `layout.Post` (a
    public card holding only lasting items); `layout.lasting_list` builds a plain list
    board's page. Nightly posts are V2 cards (decision 0007): `channels.broadcast` takes
    a `Post` or `Still`, the same copy goes to every server
  - `@keep_running` under every `@tasks.loop`, started with `start_jobs(self.bot, ...)` in
    `cog_load` (it skips them in tests, where they'd wait forever for a login). Both
    feed the `/bot-stats` Jobs tab, which shows each job's docstring (every job needs
    one, a short sentence on what it does); a job shows progress with `scheduling.note(loop,
    text)`, and background work with no loop with `scheduling.activity(name, text)`
  - `Notice` for a panel's one-line result
  - `lookup.find_postable(bot or guild, channel_id)` to get a saved channel before posting
    in it: it finds threads (`guild.get_channel` doesn't) and reopens archived ones;
    `find_channel` to only look one up
  - `database.like(text)` for a `LIKE ? ESCAPE '\'` pattern from what a player typed
    (autocomplete, search)
  - `replies.refuse(interaction, message)` for every error a player sees: private, even
    after a public `defer()` (a plain follow-up would be public too). `send_private` does
    the same for any other embed
  - `core.app_emojis` for custom emojis (decision 0008): images in a feature's folder
    (`features/valorant/emojis/`), uploaded by `load(bot, folder)` at startup;
    `get(name)` gives `"<:name:id>"` or "" until loaded, so put the icon beside the
    name (`labelled(icon, text)`), never instead of it. Never write an emoji id in code
  - `core.activity` tells the error log what was running (command, panel click, job) and
    who started it: commands, `Owned` clicks and `keep_running` jobs set it, so an error a
    feature logs itself (`logger.error`) gets Who/Where/Options on its card. New ways in
    (a listener, a non-owned panel) call `activity.start(...)`
  - `core.places.placed(rows, score)` for leaderboard places (equal scores share one: 1, 1,
    2), shown with `embeds.place_label(row["place"])`; a lookup ("#2 of 9") uses the same place
  - `core.checklist.RemoveChecklist` for a tool that removes saved entries (the
    leaderboard clean-ups): tick them in menus of 25, then Remove; never ask for
    a typed list
  - `riot.accounts.with_account` for a command whose Riot name and tag are optional
    (decision 0010): it picks the caller's link, or opens the account form, then runs
    the lookup. A game plugs into `bot.riot_links` with `register(key, Game(find,
    open))`; `features/riot` never imports a game
  - `@owner_command` for owner tools (owner only, dev server only, hidden)
  - `@app_commands.check(is_owner_or_mod_check)` for mod commands (`/help` tags them)
- Keep commands fast: the bot answers everyone on one event loop, so work that
  goes through many saved games (a whole history, every player's games) must not run
  there while someone waits. Work it out in the background when the data changes (after
  the job that saved it, at startup) and keep the result, so a command or click only
  reads it, like Games pied (`ValorantService.pi_board`: counted again only when games
  are read or the players change). Work that must run during a command goes in
  `asyncio.to_thread`, reading rows a chunk at a time (`READ_CHUNK`) and keeping only
  what it needs, never every game at once (a 1,300-game history once took ~150 MB on a
  1 GB server). Don't cache big API answers a job reads once (`keep=False`).
- Screens in the Components V2 style (decision 0005: panels, not simple results) extend
  `core.layout.OwnedLayout` (it shares `OwnedView`'s owner check and `close()` through
  `views.Owned`): `draw()` adds a `layout.card(...)` of `heading`/`text`/
  `small`/`divider`, `top(text, url, alt)` (the heading lines beside the screen's
  picture, with its alt text; `picture(url, alt)` for any other thumbnail, never
  `discord.ui.Thumbnail` directly), `section(text, button)` (a row with its button beside it) and
  `row(...)` items, buttons made with `layout.button(label, callback)`; `open(interaction)` sends it (also after a defer), `show(interaction)`
  redraws it on a click (clearing any old embed, so an embed message can switch to it).
  A plain list in pages (a leaderboard) extends `layout.PagedList`: it draws
  `page_items(rows, start)` in a card, `footer(...)` adds "Page 2/3" when there are pages,
  and Previous/Next show only with more than one page.
  A screen with tabs builds each tab as a `layout.Page` (name, icon, headline, body items,
  footnote) and draws `layout.page_items(subject, page, url, alt)`: `## icon subject`, the
  page's name and headline beside the picture, the body, the footnote last (`/stats`,
  `/player`, `/tft stats`, `/valorant stats`). Background work redraws a screen with
  `update()` (it stays greyed out after a timeout); the first edit also clears the embed,
  so a loading embed can become the screen. Build a screen's items directly (never an
  embed turned into a card).
  Two other bases: `layout.Still(*items)` for a card with nothing to press
  (`/profile`: not a panel, so never greyed out), and `layout.LastingLayout` for a
  public panel whose buttons must work after a restart (the lottery panel: fixed
  `custom_id`s, one copy registered with `bot.add_view` in `cog_load`, each post
  redrawn with `edit(view=..., embed=None)`). Never subclass `LayoutView` directly.
  A button anyone may press on an owned panel (How to play) sets `button.anyone = True`;
  don't override `interaction_check` for it. To put a different screen on a panel's
  message outside a click (a game that timed out), call `panel.edit_panel(new_view)`: it
  picks the message, the newest click's token or the channel, like `close()`. Tests read a screen with `layout_text(view)`;
  `press` and `pick` reach buttons and menus inside cards. A Refresh button that calls a
  rate-limited API starts with `layout.begin_refresh(interaction, cooldown, key, what)`:
  one `core.cooldown.Cooldown` per thing looked up, shared by everyone. A finished panel
  greys out (`remove_on_timeout` only for a one-off button under a result). Every `Owned`
  panel is in `views.PANELS` (decision 0006): `main.py` greys them all out when the bot
  stops, so never leave a panel outside `Owned`. A public panel you only look through gets
  `timeout=views.UNTIL_RESTART` (no timer); past `PANEL_LIMIT` of those, the least
  recently used greys out. Games, bets, forms and private panels keep a timer (a
  private message can only be edited for 15 minutes, so it couldn't grey out later). Background work that redraws a panel goes through `update()`, which keeps a
  stopped panel greyed. Buttons under a card switch its page or act on the whole message
  (tabs, Refresh); a menu that changes what the card shows goes inside it.
- How a screen should look (lines, sections, which control to use, pictures) is in
  `docs/ui-style.md`: check a new or changed screen against it.
- Forms (modals): each input goes in a `discord.ui.Label` whose description says what the
  player can enter right now (their wallet, tickets left today); `TextDisplay` for context
  above them. A money amount uses `economy.views.AmountModal`. Give every modal
  `timeout=FORM_TIMEOUT`: a form closed without submitting is otherwise kept forever.
  Tests drive forms with `fill`, `tick`, `choose` and read `labels` (`tests/fakes.py`).
- A new feature service is built in `butterbot/services.py` (`build_services`), which
  `main.py` and the tests' `FakeBot` both use; `main.py` then sets it on the bot.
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
that fails these. The venv's tools are in `.venv/Scripts/` on Windows and `.venv/bin/` on
Linux; the venv should be Python 3.13, like CI and the server.

```bash
.venv/Scripts/ruff check .              # Linux: .venv/bin/ruff check .
.venv/Scripts/ruff format .             # Linux: .venv/bin/ruff format .
.venv/Scripts/python -m pytest -q       # Linux: .venv/bin/python -m pytest -q
```

Tests use a temporary database and the stand-ins in `tests/fakes.py`, never the real bot.
Command and button tests build the real cog on `FakeBot(db)` (the services `main.py`
builds) and call `cog.command.callback(cog, interaction, ...)`; anything that moves money
ends with `assert_books_balance(bot, *user_ids)`. See which lines a change leaves untested
with `.venv/Scripts/python -m pytest -q --cov=butterbot --cov-report=term-missing`
(`.venv/bin/python` on Linux).
`tests/test_architecture.py` checks the rules under "Writing code" (layers, SQL only in
repositories, money through the ledger, shared helpers, times, private errors). When it fails,
follow the rule; a real exception goes in that test's allowlist with its reason.

## Workflow

1. Work on a branch. Before opening the PR, review the branch's diff with `/simplify` (reuse,
   duplication, code in the wrong layer) and `/code-review` (bugs), and fix what they find.
   When the change introduces a convention (a new shared helper, a "never do X"), add it to
   CLAUDE.md and a check for it to `tests/test_architecture.py`, so later code can't drift.
   When players will notice the change, add a version at the top of `CHANGELOG.md` (minor
   bump for anything new or changed, patch bump for fixes only; see the file's header): the
   first start on `main` after the merge posts it to every patch notes channel, so write it
   for players. Internal work (tests, refactors, deploy) gets no entry and no version.
   A PR that finishes a slice from `PLAN.md` also ticks it off there (moves it to Done with
   its PR number). Then open the PR, and end its body with the attribution line.
2. "Test on server": follow `/test-on-server`.
3. **Merge only when the owner says "merge"**: follow `/merge`.
4. After merging: follow `/post-merge`.
5. Changing `deploy/*.service` or `*.timer` needs the units reinstalled on the server (the
   `sed`/`tee` loop in `deploy/setup.sh`, then `sudo systemctl daemon-reload`).
6. A PR built on another branch (stacked): follow `/stacked-pr`.
7. Fix a player's account with `/player` (logged, undoable, written to the ledger), not by
   editing the database. To read the database on the server, open it read-only:
   `sqlite3.connect("file:database/database.db?mode=ro", uri=True)`.

## Windows quirks

These apply on Windows only; on Linux, git and the shell keep LF as is.

- Git converts line endings; committed files must have LF. Check with
  `git show HEAD:<file> | tr -cd '\r' | wc -c` (should print 0).
- Edit with the Edit tool. In a script, read and write as UTF-8 (`python -X utf8`) and write
  with `newline="\n"`. Bash heredocs mangle `\n` and `\x..` escapes inside Python strings.
- Anchor `.gitignore` folder patterns (`/backups/`): a bare `backups/` also hides
  `butterbot/features/backups/`, and ruff then skips those files too.

## Before suggesting "next steps"

Read `PLAN.md` first: its "Up next" list is the agreed order of slices. Then read
`git log --first-parent origin/main`: an older plan may already be done. Then check each idea
against the code itself (grep for it), and say which ones you checked: a plan, memory or PR
title can be stale in either direction.
