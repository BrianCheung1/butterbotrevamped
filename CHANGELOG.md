# Changelog

What changed for players in each version of Butterbot, newest first. When the bot starts on
`main` with a version it hasn't announced yet, it posts it to every server's patch notes
channel; `/patchnotes` shows them all.

Each player-facing pull request adds a version at the top: the minor number goes up for
anything new or changed (2.1.0 → 2.2.0), the patch number for fix-only releases
(2.2.0 → 2.2.1). Sections are `New`, `Changed`, `Fixed` and `Removed`, one `- ` line per
change. Tests, refactors and other internal work aren't listed.

## 2.0.0 - 2026-12-11

### New
- 🔢 Updates now have version numbers. Each one is posted here automatically, and
  `/patchnotes` lets you page through every version or pick one.
- 🖥️ Butterbot now runs around the clock on its own server, and updates within minutes of a
  change.

### Changed
- 🔒 Error messages are always private, including the ones that sometimes showed to the whole
  channel after a slow command.
- 🔒 Level-ups from `/mine` and `/fish` show only to you.

### Fixed
- 💸 Playing again without enough money keeps your last result on screen and tells you
  privately why.
