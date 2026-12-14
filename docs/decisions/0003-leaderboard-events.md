# 0003: Daily leaderboards events are a second events column

## Context

The Daily leaderboards channel gets three nightly posts from three features: the server
leaderboards (stats), the Valorant leaderboard (valorant) and the lottery draw (lottery).
A server without Valorant players or one that doesn't use the lottery still got those posts;
the only way to stop them was to turn off all three. The mod log already lets a server pick
its events (0002).

## Options

1. **An events menu like the mod log's:** a `leaderboard_events` TEXT column on
   `guild_settings` (NULL: all three). `ChannelType.events`/`events_column` make the panel's
   menu and the saving generic, and `ChannelService.broadcast(..., event=)` / `wants()` skip
   servers that turned a post off.
2. **Split into three notifications** (Server leaderboards, Valorant leaderboard, Lottery
   results), each with its own channel. Most flexible, but two more channel columns, two more
   buttons on the overview, and existing servers would need moving over.
3. **Leave it** all-or-nothing.

## Choice

Option 1 (owner, 2026-12-14). Each poster names its event (`rules.SERVER_BOARDS`,
`VALORANT_BOARD`, `LOTTERY_DRAW`); the stats daily post loops servers itself and asks
`ChannelService.wants`.

## Why

Same model as the mod log, so the panel has one way to choose events, and servers that never
chose keep every post. Revisit (option 2) if servers ask to send the boards to different
channels.
