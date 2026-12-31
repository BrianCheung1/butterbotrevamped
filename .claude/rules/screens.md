---
paths:
  - "butterbot/**/views.py"
  - "butterbot/**/shop.py"
  - "butterbot/**/help.py"
  - "butterbot/core/layout.py"
  - "butterbot/core/views.py"
  - "butterbot/core/pagination.py"
---

# Screens and forms

- Screens in the Components V2 style (decision 0005) extend `core.layout.OwnedLayout`,
  `layout.PagedList` (a list in pages), `layout.Still` (nothing to press) or
  `layout.LastingLayout` (buttons that work after a restart); never `LayoutView`
  directly. A command's screen that must work after a restart or crash is drawn from
  its state by `core.lasting` instead (decision 0015, `docs/screens.md`). Build items directly with `layout.card`/`top`/`section`/`row`, never an embed
  turned into a card; tabs are `layout.Page`s drawn with `layout.page_items`. At most 2
  rows of buttons under a card: past 5 views, pick them in a dropdown inside it
  (`docs/ui-style.md`, Controls; not checked by a test, as rows depend on the data).
  A lasting button that opens a form can't be `core.lasting` (it defers every click):
  use a `DynamicItem` with the state in its custom_id, like the bet card
  (`bets/views.py`). Redraw from
  background work with `update()`. Every panel is `Owned` so it greys out when the bot
  stops. How to build one (sending, redrawing, Refresh cooldowns, timeouts, tests) is in
  `docs/screens.md`; read it before writing or changing a screen.
  A private panel replaces its owner's last one of the same kind (decision 0013): give
  panels that should replace each other one `private_kind`.
  A private reply with no buttons that repeats on every click (a "Bet placed") does the
  same with `PRIVATE.keep(user_id, kind, None, message)`.
  `limited = False` keeps a no-timer panel out of `PANEL_LIMIT`: only for one there's at
  most one of per server that ends on its own (the music player); each needs a reason in
  `UNLIMITED` in `tests/test_architecture.py`.
- How a screen should look (lines, sections, which control to use, pictures) is in
  `docs/ui-style.md`: check a new or changed screen against it.
- Forms (modals): each input goes in a `discord.ui.Label` whose description says what the
  player can enter right now (their wallet, tickets left today); `TextDisplay` for context
  above them. A money amount uses `economy.views.AmountModal`. Give every modal
  `timeout=FORM_TIMEOUT`: a form closed without submitting is otherwise kept forever.
  Tests drive forms with `fill`, `tick`, `choose` and read `labels` (`tests/fakes.py`).
