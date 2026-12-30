# 0016: Emoji requests are kept in a table

## Context

An emoji request (`/emote copy`, Copy emoji) waits up to a day for a moderator. It
lived only in memory: every deploy restarts the bot, which greyed the request out, so
requests regularly died before anyone answered. The owner asked for it to keep working
through restarts (decision 0015 covers the other screens). A request comes from any
link or an uploaded file, whose Discord links expire, so it can't be rebuilt from its
button's custom_id alone.

## Options

1. **A small `emote_requests` table** (message, channel, server, who asked, name,
   expiry). The prepared image goes on the request message as its own attachment, and a
   click reads it back from there, so no image is stored. Approve and Deny are
   `core.lasting` buttons; the table makes sure a request is answered once. An hourly
   job still closes requests nobody answered and DMs whoever asked, as before.
2. **No table**: the name, who asked and the expiry in the buttons' custom_ids (fits in
   100 characters), the image on the message. Works after restarts, but nothing closes
   an unanswered request on its own or tells the requester: it only says "expired" when
   someone clicks it. Two moderators clicking at once can't be told apart after a
   restart.
3. **Leave it**: requests keep dying on restart.

## Choice

Option 1 (owner, 2026-12-30).

## Why

It keeps today's behaviour (one answer, an expiry DM) and adds only six columns, with
no image in the database. Revisit if requests need a history (the row is deleted once
answered or expired).
