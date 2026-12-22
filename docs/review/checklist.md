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
| Economy | a new player's first commands at once | ✅ fixed: logged a false `Error creating user` per extra command; now `INSERT OR IGNORE` |
| Gambling | 20 rolls / slots at once | ✅ no double bet, no open bets left |
| Gambling | blackjack buttons | ✅ per-game lock; settle can't pay twice |
| Gambling | "Roll again" / "Spin again" double-click | ✅ fixed: played two games on one message; now the second click is refused |
| Lottery | 20 buys at once | ✅ stops at 100 tickets, charged exactly |
| Lottery | draw | ✅ `INSERT OR IGNORE` on the draw date: pays once |
| Steal | two thieves, one target | ✅ one gets through |
| Steal | one thief, two targets | ✅ one gets through |
| Heist | same player joins x5 + another heist | ✅ one bet; restart refunds open bets |
| Work | /mine twice at once | ✅ fixed: opened two sessions (doubled the click rate); now one |
| Work | shop buys, equip | ✅ check and pay in one transaction |

### Fixed (PR: review/concurrency)
1. **Work:** reserve the session slot before the first `await` in `Work._work`,
   and release it if the reply fails.
2. **Replays:** `self.stop()` before `defer()` in `Replays.replay`, so a
   second click sees the view finished and is refused.
3. **New player:** `INSERT OR IGNORE` in `DatabaseManager.create_user` (and
   don't log a lost race as an error).

## Pass 2: live boards, 2026-12-18

Rendered from a read-only copy of the live database, and read in code.

| Board | Check | Result |
|---|---|---|
| Lottery panel | updates on a buy | ⚠️ every buy edits every live panel with no batching; two buys close together can finish out of order and leave a panel showing the **older** numbers |
| Lottery panel | after a restart | ⚠️ old panels' buttons work, but their numbers stay stale (even yesterday's draw) until someone **buys**; a click alone doesn't redraw |
| Lottery panel | idle | ✅ stops updating after 15 quiet minutes, buttons removed |
| Lottery draw | missed while offline | ✅ caught up on start |
| Daily interest | missed while offline | ⚠️ a `time=` loop skips a day the bot was down at midnight: no interest, no snapshot (none missed since 12-12) |
| Interest post | content | ⚠️ only "N bank accounts earned interest today"; posts even when N is 0 (tonight it will: no bank holds money) |
| Interest post | can be turned off | ⚠️ the only nightly post with no on/off event in `/notifications` |
| Server leaderboard | lasting buttons | ✅ survive restarts, draw fresh each click |
| Server leaderboard | shared post | 💬 paging or switching board changes the public post for everyone looking at it |
| Server leaderboard | "Best gamblers" | 💬 with everyone down, the 🥇 shows **−$6,000** under "Best gamblers" |
| Server leaderboard | deleted channel | ⚠️ skipped silently (other posts log a warning) |
| Valorant / TFT boards | content | 💬 no movement since yesterday (↑2 / ↓1); "refresh every 6 hours" but no "updated at" |
| All nightly posts | style | 💬 still embeds (known; the V2 plan lists them) |

✅ fine · ⚠️ fix proposed · 💬 your call

Decided 2026-12-19: keep the shared post; "Nobody's up yet"; Valorant/TFT show "Updated at" (no movement arrows); nightly posts move to V2 (next PR). The interest post already has its own on/off (its channel), so no event was added. Fixed in PR review/live-boards: the lottery redraws, restart redraw, interest catch-up, interest post, deleted-channel warning.

## Pass 3: Valorant, 2026-12-19

Read in code; each stats tab rendered as text from the test games.

| Where | Check | Result |
|---|---|---|
| Two people, same player | concurrency | ✅ per-player lock around the game sync; shared API requests deduped; one Refresh cooldown per player, whoever asks |
| Refresh while games load | concurrency | ✅ Refresh is off until loading ends, so a screen never has two loaders |
| `/valorant mmr` menu + Refresh | concurrency | ✅ take turns (lock), chart and card go out in one edit |
| Stats loading screen | self-updating | ✅ edits itself after each pass; resumed or closed after a restart |
| Stats screen, tab click as loading ends | concurrency | ⚠️ found on the server: a click's redraw and the background redraw raced, Discord kept one's buttons while the bot listened for the other's, and the screen stopped answering (no error logged); fixed for every screen with a lock in `OwnedLayout` |
| Name/tag autocomplete | commands | ⚠️ `@name` found nothing |
| Valorant board | self-updating | ✅ ranks refreshed every 6 hours; "Ranks updated" shown |
| Stats: Maps / Agents / Matches menus | card UI | ⚠️ the map, agent and game pickers sit **under** the card; the rule (and `/valorant mmr`) puts a menu that changes the card **inside** it |
| Stats: Matches tab | card UI | ⚠️ its heading uses 🔫 (the Weapons icon); its tab button is 📜 |
| `/valorant leaderboard name tag` | card UI | ⚠️ still an old embed (position, rank, updated); everything else in Valorant is a V2 card |
| `/valorant leaderboard name tag` | commands | ⚠️ `@name` isn't cleaned like in `stats`/`mmr` (`_clean`), so `@Bob` isn't found |
| Stats: Overview | readability | 💬 about 30 lines (record, K/D/A, form, averages, openers, party, rounds, most played, best); everything is there, but it's long on a phone |
| Command texts, errors | commands | ✅ every option described, name/tag autocomplete, errors say what to do next |
| `/valorant-remove`, bulk remove | card UI | 💬 mod-only tools still reply with an embed (only mods see them) |

✅ fine · ⚠️ fix proposed · 💬 your call

Decided 2026-12-19: keep the Overview as it is (the full summary; the tabs hold the detail) and the mod tools' embeds. Fixed in PR review/valorant: menus inside the card, the Matches icon, the leaderboard lookup card and `@name` (also in autocomplete), and the screen race.

## Pass 4: TFT, 2026-12-19

Read in code; each tab rendered as text from the test games.

| Where | Check | Result |
|---|---|---|
| Two people, same player at once | concurrency | ⚠️ both download the same new games (up to 30 requests each) on a Riot dev key of 100 per 2 minutes; Valorant shares one download per player |
| Refresh | concurrency | ✅ one cooldown per player, whoever asks; no background redraws, so no click race |
| Rank job / daily board | self-updating | ✅ every 6 hours at low priority, stops at Riot's limit; board shows "Ranks updated"; skipped when empty |
| Comps / Matches menus | card UI | ⚠️ the comp and game pickers sit under the card (Valorant's are inside now) |
| `region` option | commands | ⚠️ defaults to NA even for a saved player from another region, who then gets "no TFT games in NA"; Valorant uses the player's own |
| Name/tag autocomplete | commands | ⚠️ a typed `@` or `#` finds nothing (fixed in Valorant) |
| Overview | readability | ✅ short; "42 ranked games this set" (Riot's count) beside "last 4 games" (the ones looked at) both labelled |
| `/tft leaderboard` | commands | 💬 no name/tag lookup of one player's place, which Valorant has |
| Separators | card UI | 💬 TFT uses `│` and `·`, Valorant `•` |

✅ fine · ⚠️ fix proposed · 💬 your call

Decided 2026-12-19: no `/tft leaderboard` lookup, separators stay. Fixed in PR review/tft: one download per player, the saved region, menus in the card, autocomplete `@`/`#`.

## Pass 5: profile and stats, 2026-12-19

Rendered from a copy of the live database (the richest player), and read in code.

| Where | Check | Result |
|---|---|---|
| Reads | concurrency | ✅ read-only, nothing to clash |
| `/stats` tabs | concurrency | ⚠️ a tab sets itself before its page loads: two quick clicks can finish out of order and leave one tab lit over the other's page |
| `/leaderboard board:x`, then the menu | concurrency | ⚠️ the menu sets the board before loading it; a Next click in that moment draws a board that isn't loaded yet (an error) |
| `/stats` pages | self-updating | ✅ each tab loads fresh; the open tab can't be reloaded, but any other tab and back does it |
| `/profile` | self-updating | ✅ a snapshot card (`Still`), as intended |
| Games page vs Gambling profit | data | ⚠️ the Games page's "Overall net −$90,943" and the profile's "Gambling profit −$81,187" disagree without saying why (the board also counts heists and the lottery) |
| Lottery page | data | ⚠️ "Last on 2026-12-16" is a plain date; every other time is a Discord timestamp in the reader's own time zone |
| Records page | data | ✅ "Since …" explains why its game count is lower than the Games page's |
| `/stats @bot` | commands | ⚠️ shows a bot's empty stats; `/profile` refuses bots |
| Command texts | commands | ✅ every option described; `page` opens a tab directly |

✅ fine · ⚠️ fix proposed · 💬 your call

Decided 2026-12-19: all five fixed in PR review/profile-stats ("Games net" with a note on what Gambling profit adds).

## Pass 6: movies, info, admin (and what's left), 2026-12-22

| Where | Check | Result |
|---|---|---|
| `/movie add` | card UI | ⚠️ the search picker was the last old embed panel, menu outside a card → fixed: V2 screen, poster beside the title, menu inside the results card |
| `/movie add`, picking a movie | commands | ⚠️ OMDb was asked before answering Discord (over 3 s fails the click) → fixed: answers first |
| `/movie add`, a failed lookup | commands | ⚠️ showed the raw error → fixed: the same friendly texts as the search |
| `/movie remove` twice at once | concurrency | ⚠️ both said "removed" → fixed: the second is told it's already off the list |
| `/movie add` saving | concurrency | ✅ `ON CONFLICT DO NOTHING`: "Already on this server's list" |
| `/help` | card UI | ✅ menu inside the card, sections built from the live commands |
| `/bot-stats` | self-updating | ⚠️ pages built once on a panel open until a restart → fixed: Refresh |
| `/invite` | commands | 💬 asks for Administrator; the bot needs far less |
| Owner tools (`/reload`, `/sync`, `/restart`, `/player`) | commands | ✅ owner only, dev server only |
| `/mute` | commands | 💬 no duration means 28 days (Discord's most), easy to do by mistake |
| `/unmute` someone not muted | commands | ⚠️ said "can talk again" → fixed: "isn't muted" |
| Old embed panels left | card UI | 💬 one-button results (Work again, Equip now, Protected) are fine as embeds; bigger ones could move to V2 later: patch notes pages, heist lobby, `/title` and `/equip` pickers, emote approval/delete, `/player` |
| Money features' cards | card UI | ✅ converted and checked in #110–#114 (V2, consistency pass); concurrency in Pass 1 |

✅ fine · ⚠️ fixed in this PR · 💬 your call
