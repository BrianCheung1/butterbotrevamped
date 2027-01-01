# 0018: A movie board per person

## Context

The movie board (decision 0012) was one public message per server, posted by a mod
with `/movies`. Its sections page 5 at a time (1.117.0). The owner wanted whoever posts
a board to turn its pages in place, and didn't want a later `/movies` to take the board
away from them: "Everyone controls their own board but it's still the server's board."
The board's place lived in two `guild_settings` columns, which only hold one board.

## Options

1. **A `movie_boards` table**: one row per posted board (message, channel, owner, each
   section's page). Anyone's `/movies` posts their own board and replaces only their own
   older one. Every board shows the same list and is redrawn on any change. Costs a
   table and one edit per board on every change.
2. **One board, with the first poster keeping control**: no new table, but it needs an
   owner column, and a mod who moves the board can't page it.
3. **One board, pages shared by everyone**: anyone's click turns it for the whole
   channel, and readers see it jump.

## Choice

Option 1 (owner, 2027-01-01). Anyone can run `/movies` (not only mods), one board a
person a server. On your own board, Previous and Next turn it (the pages are saved, so
a redraw or a restart keeps them). On anyone else's board you get your own private copy
a page on, and its Home buttons bring you back to the pages you left. The board from
before this change moves into the table with owner 0 at startup: nobody turns it, and
the next `/movies` in that server replaces it. The two `guild_settings` columns are
left empty, not dropped.

## Why

It is what was asked, and each board stays simple: its owner turns it, and everyone
else reads it or makes a copy. Revisit it if servers fill up with boards: a cap per
server, or letting mods remove other people's boards.
