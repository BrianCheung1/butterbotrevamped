# Building screens

How a Components V2 screen is put together in code (decision 0005). How it should *look*
is in [`ui-style.md`](ui-style.md). The short rules are in `CLAUDE.md`.

## The bases

- **`core.layout.OwnedLayout`**: a panel that belongs to one person. It shares
  `OwnedView`'s owner check and `close()` through `views.Owned`.
- **`layout.PagedList`**: a plain list in pages (a leaderboard). It draws
  `page_items(rows, start)` in a card; `footer(...)` adds "Page 2/3" when there are pages,
  and Previous/Next show only with more than one page.
- **`layout.Still(*items)`**: a card with nothing to press (`/profile`). Not a panel, so
  never greyed out.
- **`core.lasting`**: a command's screen that keeps working after a restart or crash
  (decision 0015: the command leaderboards, `/help`, `/patchnotes`). Nothing is kept in
  memory: each control's custom_id holds the screen's key, its owner (0: anyone) and a
  short state ("pi.t.fb.2"), and a click draws that state again as a `layout.Post`.
  Register the renderer in `cog_load` (`lasting.register(bot, key, render)`),
  build controls with `lasting.button`/`tab`/`pages`/`menu` (each with its own `slot`),
  and read any state back safely: an old button may name a tab or page that's gone.
  `layout.owned_list` is `lasting_list` with an owner. Someone else's click gets the
  page it opens privately, drawn with them as the owner. Tests follow a click with
  `redrawn(interaction)`.
- **`layout.LastingLayout`**: a public panel whose buttons must work after a restart (the
  lottery panel): fixed `custom_id`s, one copy registered with `bot.add_view` in
  `cog_load`, each post redrawn with `edit(view=..., embed=None)`.
- Never subclass `LayoutView` directly.

## Drawing

- `draw()` adds a `layout.card(...)` of `heading` / `text` / `small` / `divider` items.
- `top(text, url, alt)`: the heading lines beside the screen's picture, with its alt
  text. `picture(url, alt)` for any other thumbnail; never `discord.ui.Thumbnail`
  directly.
- `section(text, button)`: a row with its button beside it. `row(...)` for a row of
  controls. Buttons are made with `layout.button(label, callback)`.
- Build a screen's items directly, never an embed turned into a card.

## Tabs

A screen with tabs builds each tab as a `layout.Page` (name, icon, headline, body items,
footnote) and draws `layout.page_items(subject, page, url, alt)`: `## icon subject`, the
page's name and headline beside the picture, the body, the footnote last. Used by
`/stats`, `/player`, `/tft stats` and `/valorant stats`. Every tab is a `tab_button`.

## Sending and redrawing

- `open(interaction)` sends the screen (also after a `defer`).
- `show(interaction)` redraws it on a click, clearing any old embed, so an embed message
  can switch to it.
  A click Discord already dropped (answered after 3 s, error 10062) is redrawn through
  `edit_panel` instead: a redraw's new items only listen once they're on the message, so
  without that every later click on the panel would be dropped too.
- Background work redraws a screen with `update()`. It keeps a stopped panel greyed out,
  and the first edit also clears the embed, so a loading embed can become the screen. If
  the message was deleted, `update()` stops the panel quietly (`panel.gone`).
- To put a different screen on a panel's message outside a click (a game that timed out),
  call `panel.edit_panel(new_view)`: it picks the message, the newest click's token or
  the channel, like `close()`.

## Buttons and menus

- Buttons under a card switch its page or act on the whole message (tabs, Refresh). A menu
  that changes what the card shows goes inside the card.
- Watch custom emojis in menus that multiply (one per player): five agent menus with
  faces (the old `/valorant matchup`) made Discord fail every edit (500, then "This
  interaction failed"), even with only 75 faces, while four menus with 96 worked.
  Discord gives no reason, so test the biggest case live.
- A button anyone may press on an owned panel (How to play) sets `button.anyone = True`;
  don't override `interaction_check` for it.
- A Refresh button that calls a rate-limited API starts with
  `layout.begin_refresh(interaction, cooldown, key, what)`: one `core.cooldown.Cooldown`
  per thing looked up, shared by everyone.

## Private panels

- Opening a panel privately (`open(interaction, ephemeral=True)`) deletes the same
  person's last private panel of the same kind, so clicks don't pile them up (decision
  0013). The kind is the class name; panels that should replace each other set the
  same `private_kind` (the movie board's cards and search). It only works for 15
  minutes: an older one stays, greyed out by its timeout.
- A screen worth sharing (a player's stats) overrides `open_copy(interaction, pressed)`:
  someone else's click then opens their own private copy (same data, nothing looked up
  again, `timeout=views.COPY_TIMEOUT`) instead of "These buttons aren't yours". It opens
  where they pressed: tabs pass `key=` to `tab_button`, read back as `pressed.tab_key`.
  `/valorant stats`, `/valorant mmr` and `/tft stats` do this. Tests click as Discord
  does, owner check first, with `press_as`.

## Timeouts and restarts

- A finished panel greys out (`remove_on_timeout` only for a one-off button under a
  result).
- Every `Owned` panel is in `views.PANELS` (decision 0006): `main.py` greys them all out
  when the bot stops, so never leave a panel outside `Owned`.
- A public panel you only look through gets `timeout=views.UNTIL_RESTART` (no timer); past
  `PANEL_LIMIT` of those, the least recently used greys out. A panel there's one of per
  server that ends on its own (the music player) sets `limited = False` to stay out of it.
- Games, bets, forms and private panels keep a timer: a private message can only be
  edited for 15 minutes, so it couldn't grey out later.
- Greying out on stop only runs on a clean shutdown. After a crash, every panel that
  isn't lasting still looks usable and answers "This interaction failed".

## Every panel: timers, edits and restarts

Keep this up to date when a panel is added or its timer changes. "Edits itself" means
the bot redraws it without a click.

**Lasting**: never times out, works after a restart or crash, not in `PANELS`:

| Panel | Edits itself | How it lasts |
|---|---|---|
| Lottery public panel | After a ticket is bought, each new day, at startup | `LastingLayout`; where they are kept in `database/cache/lottery_panels.json`; one live per channel, past `LIVE_LIMIT` (50) the oldest freezes with its buttons off |
| Movie boards (one a person) | After any add, rating, Now watching, watched or remove, and when its owner turns a page | `LastingLayout`; each is a `movie_boards` row with its pages (decision 0018), forgotten if deleted |
| Nightly leaderboards (server, Valorant, TFT) | No: a new post each night | `pagination.lasting`: the custom_id holds board, part and page, a click draws it fresh |
| Streak reminder DM | Once, when Claim daily takes its button off | `LastingLayout` |
| `/profile` Stats buttons | No | Dynamic item (`riot/cog.py`) |
| `/leaderboard`, `/valorant leaderboard`, `/tft leaderboard` | No: each click draws the board as it is then | `core.lasting` (decision 0015): owner and state in each custom_id |
| `/help`, `/patchnotes` | No | `core.lasting` |
| Bet card (`/bet start`) | After each stake; until it's settled or cancelled, sent again at the bottom once 5 messages are under it (at most every 30 s; `Sticky`, in memory, from `on_message`); sent again at the bottom of the chat (old one deleted) once when betting closes (a timer per bet, on time, or End betting now; the 2-minute job catches a missed one; `bets.reposted`), and again when it's settled, cancelled or given back (edited in place if that send fails) | Dynamic item `bet:{id}:{action}` (`bets/views.py`; not `core.lasting`, which defers every click, and a stake opens a form); the bet and its stakes are in `bets` / `bet_stakes` (decision 0017). Its Manage bet and Pick winner panels (opener or mods) are private, 5 min, and replace each other (`private_kind = "bet"`); each "Bet placed" replaces the last (`PRIVATE.keep` with no panel) |
| Emote request (mods) | Once answered, or by the hourly expiry check | `core.lasting` buttons; the request is in `emote_requests` (decision 0016), its image on the message |
| Link buttons (mod log Jump to message, `/invite`, Tracker.gg) | No | Links: nothing to answer |

**Until restart**: `UNTIL_RESTART`, in `PANELS`, count toward `PANEL_LIMIT` (50):

| Panel | Edits itself |
|---|---|
| `/valorant stats` | While its games load, until done or out of time |
| `/valorant mmr`, leaderboard lookup card | No |
| `/stats`, `/tft stats` | No |
| Music panel | Song timer every 15 s while playing, and on queue changes; greys out when the music stops. One per server, so `limited = False`: never pushed out by the limit |

**Timed**: grey out when the time ends (and on a clean stop):

| Timer | Panels | Why |
|---|---|---|
| 60 s | `/give` confirm (button taken off) | A quick yes or no |
| 3 min | Blackjack game, `/shop`, `/equip`, movie picker, Tonight's pick | Prices and balances read when it opened |
| 5 min | Blackjack result and play again, `/bank`, `/steal`, `/lottery` tickets, remove checklists, Protected players (private), emoji picker, `/emote delete` | Money moves, a list read when it opened, or private |
| 10 min | `/settings notifications`, `/link`, movie card and search, song picker (all private); every form | A private message can be edited for 15 minutes |
| 15 min | `/player` (private), `/work` sessions (edited to "session ended"), `/bot-stats` | The session's length; live numbers go stale |
| Countdown + 60 s | Heist lobby (redrawn when the countdown ends) | The game's rules |

**No buttons, never edited**: command replies (one-line facts), error log posts, backups,
patch notes posts.

## Tests

Tests read a screen with `layout_text(view)`; `press` and `pick` reach buttons and menus
inside cards (`tests/fakes.py`).
