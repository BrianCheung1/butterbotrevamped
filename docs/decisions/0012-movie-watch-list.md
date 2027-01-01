# 0012: Movies remember when they were watched and how people rated them

Partly replaced by 0018 (a board per person, anyone posts one).

## Context

`/movie list` was one list of titles to watch. The owner wanted it to be a watch list:
mark a movie watched (with the date), let people rate it, and keep what was watched
apart from what's still to watch. The list also called nothing but the database, so each
page stayed fast; a card with the poster and plot needs the movie's details.

## Options

1. **Columns on `movies` plus a `movie_ratings` table.** `watched_at`, `watched_by_id`
   and `watched_by_name` on the movie (one watch per server), and one rating row per
   person per movie (score 1-10). The details OMDb gives at add time (year, runtime,
   genre, director, actors, plot, poster, IMDb rating) are saved on the movie too, so a
   card never waits on OMDb.
2. **A `movie_watches` table** (one row per viewing). Keeps rewatches, but every list
   read needs a join to know if a movie was watched, and nobody asked for rewatches.
3. **Ratings as a JSON column on `movies`.** No new table, but a rating can't be changed
   without rewriting everyone's, and the average can't be counted in SQL.

## Choice

Option 1 (owner, 2026-12-28), shown on one board per server (`/movie board`, posted
by a mod) that anyone can use:

- **Anyone** adds movies and rates them, any time (one score each, changeable).
- **Whoever added a movie, or a mod**, marks it watched, undoes that or changes the date.
- **Remove**: whoever added it while it's still to watch, or a mod (a watched movie's
  ratings only go when a mod removes it). Removing a movie removes its ratings.
- The board is a public `LastingLayout` (it works after a restart), redrawn whenever
  anything changes; every control answers privately, except Pick for tonight, which
  posts its pick. Where it is goes in two `guild_settings` columns
  (`movie_board_channel_id`, `movie_board_message_id`): one per server, like the other
  channel settings, so no new table. Posting it again moves it. `/movie list` is gone:
  the board's Full list does its job.

Movies saved before this have no details: their card loads them from OMDb once and
saves them. Votes ("I want to watch") and a Top rated tab come next, as a `movie_votes`
table.

**Comments (2026-12-30, 1.97.0).** The adder can leave an optional note when saving
(`movies.added_note`) and anyone can add an optional comment with their score
(`movie_ratings.comment`), up to 120 characters each. Columns on the existing tables, not a
new table: one note per movie and one comment per rating, so they live and go with the
row they describe. The card shows each quoted, escaped (no formatting or pings), and
shows fewer ratings when long comments would overfill it.

**One rating control (2026-12-30, 1.98.0).** The card's rating menu went: Rate & comment
(Edit rating once rated) does both, its score menu already on your current score. Only
the adder can edit their note (Edit note, Add note when empty): it's in their words. Its score menu's "None" (1.99.0) removes your rating and comment.
