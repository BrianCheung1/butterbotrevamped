# Review checklist

One pass per feature: concurrency, self-updating, embeds/cards, commands.
Tests for the concurrency pass: `tests/review/test_concurrency.py`.

## Pass 1: concurrency (money features), 2026-12-18

| Area | Check | Result |
|---|---|---|
| Economy | 20 gives from one wallet at once | ✅ never overdraws, books balance |
| Economy | gives both ways at once | ✅ total kept |
| Economy | deposits + withdrawals at once | ✅ total kept, nothing negative |
| Economy | /daily x20 at once | ✅ pays once |
| Economy | a new player's first commands at once | ⚠️ one row, but each extra logs a false `Error creating user` (UNIQUE) to the error log channel |
| Gambling | 20 rolls / slots at once | ✅ no double bet, no open bets left |
| Gambling | blackjack buttons | ✅ per-game lock; settle can't pay twice |
| Gambling | "Roll again" / "Spin again" double-click | ❌ plays two games on one message (money right, the two results fight over the message) |
| Lottery | 20 buys at once | ✅ stops at 100 tickets, charged exactly |
| Lottery | draw | ✅ `INSERT OR IGNORE` on the draw date: pays once |
| Steal | two thieves, one target | ✅ one gets through |
| Steal | one thief, two targets | ✅ one gets through |
| Heist | same player joins x5 + another heist | ✅ one bet; restart refunds open bets |
| Work | /mine twice at once | ❌ two sessions: doubles the click rate and gets around the anti-auto-clicker |
| Work | shop buys, equip | ✅ check and pay in one transaction |

### Fixes proposed
1. **Work:** reserve the session slot before the first `await` in `Work._work`,
   and release it if the reply fails.
2. **Replays:** `self.stop()` before `defer()` in `Replays.replay`, so a
   second click sees the view finished and is refused.
3. **New player:** `INSERT OR IGNORE` in `DatabaseManager.create_user` (and
   don't log a lost race as an error).
