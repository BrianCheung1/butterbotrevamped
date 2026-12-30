# 0013: A private panel replaces the person's last one

## Context

Private (ephemeral) panels pile up: every click on the lottery or movie board, and
every new `/notifications`, `/link` or `/equip`, sends another private message, and the
old ones stay until dismissed. Discord can't answer a new command or click by editing an
older private message, but the bot can delete one while that message's token lasts
(15 minutes).

## Options

1. **In core, for every private panel.** `OwnedLayout.open(..., ephemeral=True)` deletes
   the same person's previous private panel of the same kind (its class, or a shared
   `private_kind`). No feature changes; new panels get it for free.
2. **Each feature opts in** with a helper. Only where it's asked for, but every new
   panel has to remember it.
3. **Movies only** (the board's first version). Leaves the lottery and the rest piling up.

## Choice

Option 1 (owner, 2026-12-28). `PrivatePanels` (`views.PRIVATE`, in `core/views.py`
since 1.104.0; `layout.PRIVATE` still works) keeps each person's newest private panel
per kind and deletes the message it sent (never the click's "original response", which
can be a public message), then stops the old panel.
Past 15 minutes, or once dismissed, the old one can't be deleted and just stays, greyed
out by then. Kinds keep different panels apart (`/equip` never closes `/notifications`);
the movie board's cards and search share `private_kind = "movies"`.
