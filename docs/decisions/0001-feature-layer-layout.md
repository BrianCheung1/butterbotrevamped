# 0001: Each feature is a folder split into layers

## Context

The bot was rebuilt for 1.0.0 (2026-12-09), with every command rewritten on a tested base.
Its features (economy, gambling, Valorant, ...) share money, channels and the database, and
the rebuild needed a layout where rules test without Discord and SQL stays in one place.

## Options

1. **One file per feature (a cog holding everything).** Least ceremony, but rules can't be
   tested without Discord objects, and SQL and money changes hide in command handlers.
2. **Global layers** (`butterbot/repositories/`, `butterbot/views/`, ...). Each layer is in
   one place, but one change touches many folders, and features can't be read or removed alone.
3. **A folder per feature, split by job:** `rules.py` (no Discord, no database),
   `repository.py` (SQL; writes in `db.transaction()`), `service.py`, `views.py` (no SQL) and
   a thin `cog.py`, with shared code in `core/`, which never imports a feature.

## Choice

Option 3. Small features keep only the files they need. Services shared by several features
are built once in `butterbot/services.py` and live on the bot.

## Why

Rules are plain functions that test fast without Discord; SQL lives only in repositories, so
money goes through one place (the ledger); and a feature can be read, loaded and reloaded on
its own (`core/extensions.py`). `tests/test_architecture.py` enforces the layers, so the
layout can't drift. Revisit if a feature's files grow too large to read (split within the
feature first, as Valorant did with `rounds.py` and `breakdowns.py`).
