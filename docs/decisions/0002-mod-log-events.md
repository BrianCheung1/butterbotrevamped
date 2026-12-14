# 0002: Mod log events are one column on guild_settings

## Context

The mod log posted every event (joins, leaves, bans, mutes, edits, deletes, role changes)
to one channel. Some servers want only some of them, for example only edited messages. The
choice crosses features: the `/notifications` panel (channels) saves it and the mod log
(logs) reads it.

## Options

1. **One `mod_log_events` TEXT column on `guild_settings`:** the chosen event keys,
   comma-separated; NULL means every event. No new table, and it's read in the same query
   as the mod log channel. A server that already chose won't get an event added later until
   it turns it on.
2. **A new table, one row per server and event.** Cleaner relationally, but more code than
   seven on/off choices need.
3. **Split the mod log into several notifications** (member, message, role logs), each with
   its own channel. Lets a server route each kind elsewhere, but can't give "edits only"
   without more splits, and crowds the panel's buttons.

## Choice

Option 1 (owner, 2026-12-14). The events live in `channels/rules.py` (`MOD_LOG_EVENTS`,
`parse_events`, `format_events`). Each listener passes `ChannelService.mod_log` its event
and a function that builds the embed; the function only runs when the server posts that
event, so slow work (reading the audit log) is skipped for events that are off.

## Why

Smallest change that keeps servers that never chose on every event. Revisit if servers ask
to send different events to different channels (option 3), or the list grows past what one
Discord menu holds (25).
