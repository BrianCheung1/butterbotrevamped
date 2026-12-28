# 0012: Movies remember when they were watched and how people rated them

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

Option 1 (owner, 2026-12-28). Anyone can mark a movie watched; only whoever marked it or
a mod can undo it or change its date. Removing a movie removes its ratings. Movies saved
before this have no details: their card loads them from OMDb once and saves them.
Votes ("I want to watch") and a Top rated tab come next, as a `movie_votes` table.
