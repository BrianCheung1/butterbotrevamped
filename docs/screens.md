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

## Timeouts and restarts

- A finished panel greys out (`remove_on_timeout` only for a one-off button under a
  result).
- Every `Owned` panel is in `views.PANELS` (decision 0006): `main.py` greys them all out
  when the bot stops, so never leave a panel outside `Owned`.
- A public panel you only look through gets `timeout=views.UNTIL_RESTART` (no timer); past
  `PANEL_LIMIT` of those, the least recently used greys out.
- Games, bets, forms and private panels keep a timer: a private message can only be
  edited for 15 minutes, so it couldn't grey out later.

## Tests

Tests read a screen with `layout_text(view)`; `press` and `pick` reach buttons and menus
inside cards (`tests/fakes.py`).
