---
paths:
  - "butterbot/**/*.py"
  - "tests/**/*.py"
---

# Shared helpers in `core/`

Reuse these instead of writing them again. `tests/test_architecture.py` checks many of them.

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
- `core.lasting` for a command's screen that keeps working after a restart or crash
  (decision 0015): `register(bot, key, render)` in `cog_load`, controls from
  `lasting.button`/`tab`/`pages`/`menu` whose custom_id holds the owner and state, and
  render(interaction, owner, state) returns a `layout.Post`; `layout.owned_list` for a
  plain list. Someone else's click gets that page privately, as its owner
- `Owned.open_copy` for a panel others should be able to explore (stats screens):
  their click opens their own private copy with `timeout=COPY_TIMEOUT`, on the tab they
  pressed (`tab_button(..., key=tab)`)
- `@keep_running` under every `@tasks.loop`, started with `start_jobs(self.bot, ...)` in
  `cog_load` (it skips them in tests, where they'd wait forever for a login). Both
  feed the `/bot-stats` Jobs tab, which shows each job's docstring (every job needs
  one, a short sentence on what it does); a job shows progress with `scheduling.note(loop,
  text)`, and background work with no loop with `scheduling.activity(name, text)`
- `Notice` for a panel's one-line result
- `allowed_mentions=replies.NO_PINGS` on every `message.edit(...)` without `content`:
  discord.py applies the bot's no-pings setting only to edits that pass `content`, so a
  V2 card's `<@id>` otherwise pings (sends and interaction edits always apply it)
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
- `core.background.run(coro, name)` for work started outside a command or job (a
  countdown, an announcement, a timer), never a bare `asyncio.create_task`: it keeps the
  task and logs a failure at once as "Background: {name}" (a bare task's error is
  reported late or never). A failed button, menu or form is answered and logged by
  `admin/events.py` for every panel; a class that defines `on_error` handles its own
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
  (decision 0010): it picks the caller's link and runs the lookup, or sends a private
  "Which Riot account?" card naming the command (its last argument). A game plugs
  into `bot.riot_links` with `register(key, Game(find, open))`; `features/riot`
  never imports a game
- `command_sync.sync_scope(tree, guild)` for every slash command sync (never a bare
  `tree.sync()`): the global one keeps the Activity's Launch command, which Discord
  won't let a sync drop (decision 0019)
- `@owner_command` for owner tools (owner only, dev server only, hidden, description
  starting with `checks.OWNER_TAG` so Discord's command list marks it)
- `@app_commands.check(is_owner_or_mod_check)` for mod commands (`/help` tags them)
