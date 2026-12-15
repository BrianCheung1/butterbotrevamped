# 0005: Components V2 only where the layout gains

## Context

discord.py 2.7.1 (#94) brought Discord's Components V2: `LayoutView` messages built from
Containers, Sections (text with a button or picture beside it), TextDisplays, Separators
and MediaGalleries, where Discord timestamps render in every heading. Modals gained
`Label` (a heading and description per input), `TextDisplay`, selects, checkboxes, radio
groups and file uploads. Every reply was still an embed, and every modal a bare
`TextInput`. A V2 message can't also carry embeds or content, so it needs its own base
view, and most tests read embed fields.

## Options

1. **Modals and small fixes only:** richer modals, never-expiring leaderboard buttons, one
   tab style. No V2. Least risk; panels keep their list-plus-buttons layout.
2. **Selective V2:** a shared layout builder and an owned `LayoutView` base in `core/`,
   used for the panels that gain from it (`/help`, `/notifications`, `/shop`,
   `/valorant mmr`, scoreboards, `/profile`, blackjack, the lottery panel). Simple results,
   logs, DMs and announcements stay embeds.
3. **Everything to V2:** one look for every reply, but it touches every feature and most of
   the tests for little gain on simple results.

## Choice

Option 2 (owner, 2026-12-15). Order, one PR each: modals; leaderboard buttons that never
expire and one tab style; the core V2 groundwork with `/help` as the pilot; then the panels.

## Why

The layout gains (a button beside each row, timestamps in headings, pictures inside the
layout) are in the panels; a simple result reads fine as an embed. Revisit if Discord lets
a message mix embeds and V2 components, or if the two styles side by side look wrong.
