# Changelog

What changed for players in each version of Butterbot, newest first. When the bot starts on
`main` with a version newer than the last one it announced, it posts it to every server's
patch notes channel; `/patchnotes` shows them all.

Each player-facing pull request adds a version at the top: the minor number goes up for
anything new or changed (1.4.0 → 1.5.0), the patch number for fix-only releases
(1.5.0 → 1.5.1). Sections are `New`, `Changed`, `Fixed` and `Removed`, one `- ` line per
change. Tests, refactors and other internal work aren't listed.

Versions 0.1.0 to 0.8.0 are the original bot (2025), summarised from its commits; 1.0.0 is
the rebuilt bot.

## 1.17.0 - 2026-12-11

### New
- 🔢 Updates now have version numbers. Each one is posted here automatically, and
  `/patchnotes` lets you page through every version or pick one.

## 1.16.1 - 2026-12-11

### Fixed
- 🔒 Error messages are always private, including the ones that sometimes showed to the whole
  channel after a slow command.
- 🔒 Level-ups from `/mine` and `/fish` show only to you; they were showing to everyone.
- 💸 Playing again without enough money keeps your last result on screen and tells you
  privately why.

## 1.16.0 - 2026-12-11

### New
- 🔥 `/daily` and `/balance` show your best daily streak once your current streak is below it.

### Changed
- 🕒 Times show in your own time zone everywhere: when your daily resets, when your streak
  ends and when the lottery draws.
- 💸 `/give` accepts amounts like `5k`, `50%` or `all`.
- 🕵️ `/steal`'s option is now called `user`.
- 📈 Work results and level-ups show your real level bonus (2% per level), and steal results
  show your chance as a single number.

### Fixed
- 🔒 Errors from `/valorant`, `/emote` and `/movie add` are only shown to you.

## 1.15.0 - 2026-12-11

### New
- 🗄️ The bot owner can connect a **Backups** channel in `/notifications`: a copy of the game
  database every night, so player progress survives losing the server.
- 🛡️ `/help` shows which commands are for mods only.

### Changed
- 🔇 Mods can only mute or unmute members below their highest role, and `/mute` and
  `/unmute` no longer show for members who can't use them.
- 🎬 `/movie remove` only works for whoever added the movie, or a mod.
- 📊 `/bot-stats` is now a bot-owner tool.

## 1.14.1 - 2026-12-10

### Fixed
- 🙅 Pressing someone else's panel tells you it isn't yours and which command opens your own,
  instead of "This interaction failed".
- 🌙 Nightly jobs (interest, the lottery draw, leaderboards) keep running after a one-off
  error.

## 1.14.0 - 2026-12-10

### New
- 🎟️ `/lottery` shows a **public** panel: the jackpot, tickets in tonight's draw, every
  purchase as it happens (without names) and the latest jackpot winners. Buy tickets or use
  free ones right from the panel.
- 📊 A **Lottery** page in `/stats`, and a **Lottery winnings** leaderboard. **Gambling
  profit** now counts the lottery.
- 📋 `/notifications` shows an example of what each notification posts.

## 1.13.0 - 2026-12-10

### New
- 🎟️ **Daily jackpot lottery:** `/lottery` tickets cost $1,000 (up to 100 a day), and each
  has a 1 in 500 chance at the 💎 jackpot each night. Unwon jackpots roll over and grow.
- 🎫 Every `/daily` saves you a free lottery ticket.
- 🏷️ **Titles** next to your name on `/balance` and the leaderboards, from 🥉 Hustler ($250k)
  to 👑 Butter Baron ($50M). Buy them in `/shop` and switch with `/title`.

### Changed
- 🏦 Bank interest is **0.5% a day** (was 0.1%), and each bank upgrade doubles your space for
  a quarter of what it adds. Upgraded banks got the bigger space for their level.
- 📅 `/daily` when you've already claimed shows your streak, tomorrow's reward and your
  lottery tickets, only to you.

### Removed
- 🧪 XP boosts and steal buffs left the shop. Boosts you already had kept working until they
  ended.

## 1.12.0 - 2026-12-10

### New
- 🕵️ `/steal` on its own opens a panel: how stealing works, whether you can steal now, who's
  protected, and a menu of players with your chance and what's at stake.
- ❔ Every game has a **How to play** button with its rules and payouts, and `/help` starts
  with a Getting started guide.
- 🏆 `/leaderboard` opens with an overview of every board: what it ranks, who leads and where
  you stand.

### Changed
- 💡 Short of money? The bot tells you where to get more: your bank, `/daily`, or `/mine` and
  `/fish`. Shop and bank errors say what to do next.
- ⌨️ Renamed: `/emote steal` is `/emote copy`, `/patchnote view` is `/patchnotes`, and
  options are shorter (`/leaderboard board:`, `/stats page:`, `/equip tool:`).

## 1.11.0 - 2026-12-10

### New
- 📋 `/notifications` panel for mods: every notification, what it does and where it posts,
  each turned on or off with a button. It replaces `/channel set`, `remove` and `list`.
- 🏦 `/bank` panel: your wallet, bank and tonight's interest, with Deposit and Withdraw
  buttons that take `5k`, `50%` or `all`. It replaces the separate bank commands.

### Changed
- 🔒 The bot checks it can post in a channel before saving it, and warns if the mod log is
  visible to everyone.

## 1.10.0 - 2026-12-10

### New
- 🔥 Game results show your win or loss streak and how your session is going, and celebrate a
  new biggest win or longest streak.
- 🏆 A **Records** page in `/stats`: biggest win and loss, best streaks, total wagered,
  favourite game and your last 7 days. `/stats` shows heist and steal stats too.
- 📊 New leaderboards: **Gambling profit**, **Biggest win** and **Longest win streak**.

## 1.9.0 - 2026-12-10

### New
- 🖥️ Butterbot runs around the clock on its own server.

### Changed
- 🎲 `/roll`, `/slots` and `/blackjack` don't need an amount: leave it empty to bet the same
  as last time. Type amounts your way (`5000`, `5k`, `2.5m`, `50%`, `half`, `all`), with
  suggestions as you type. Heist bets take `5k` and `2.5m` too.
- 🤫 Bet errors like "not enough money" are only shown to you.

## 1.8.0 - 2026-12-10

### New
- 📊 `/bot-stats` has **Overview / System / Data / Commands** tabs: memory and CPU, the
  running version, database totals, games played and the most used commands of all time.
- 🗑️ `/emote delete` without a name opens a menu with each emoji's picture, and asks before
  deleting.

### Changed
- 🎨 Every bot reply is a proper embed, including button warnings, emoji request DMs and
  purchase confirmations.

### Fixed
- 🔄 A `/valorant stats` message that's still loading keeps loading after the bot restarts.

## 1.7.0 - 2026-12-10

### New
- 📊 `/valorant stats` counts **every** Competitive match in the period, the whole act by
  default, with **Overview / Matches / Last game** buttons and a Tracker.gg link.
- 🧑‍🚀 New Valorant stats: ADR and your top 3 agents. First bloods, first deaths and
  placements cover every match.
- 📈 `/valorant mmr` shows an RR trend line.

### Changed
- 💾 Every match is saved, so looking a player up again is quick, and players who queue
  together share saved games.
- 🕒 The Valorant leaderboard shows when each rank was last updated, names keep the player's
  own capitalization, and acts use Riot's current names.

### Fixed
- 🔒 If a Valorant lookup fails, only you see the error.

## 1.6.0 - 2026-12-10

### New
- 🛒 New shop: pick a category, see what you own, can afford or haven't unlocked, and buy
  from the menu. Tools come with an **Equip now** button.
- 🛠️ `/equip` with no name shows your tools to pick from.

### Changed
- 📊 `/stats` has Games and Work buttons, `/leaderboard` has a menu to switch boards, and the
  daily leaderboard is a single post with a board picker.
- ⏮️ Long lists get First and Last buttons.

## 1.5.0 - 2026-12-10

### Changed
- 📅 `/daily` pays 2,000 plus 1,000 per streak day, up to 32,000 at 30 days. Claim every day
  to keep your streak; you get a reminder a few hours before it breaks.
- ⛏️ Mining and fishing have a new level curve up to level 70, with 2% more pay per level.
  Tools give +25% to +400% and cost much less.
- 🧪 XP boosts are cheaper and last an hour.

### Fixed
- 🎣 The Stone Fishing Rod gives the +50% it promises.

## 1.4.0 - 2026-12-10

### Changed
- 🃏 Blackjack plays by casino rules: the dealer checks for blackjack and stands on hard 17,
  a 21 after a split pays even money, and running out of time stands your hands.
- 🎰 Slots pays the better of a line or a fruit combo, with a new paytable where every prize
  can hit. Tap **Paytable** for the odds.
- 💰 Heists: each crew member betting 1,000 or more adds 4% escape chance, up to 48%.
- 🕵️ Steal succeeds 40–60% of the time depending on the target's wealth. Getting caught
  costs 1.5× what you tried to take, and the most you can take is 250k.

## 1.3.0 - 2026-12-10

### Changed
- 🎯 Valorant commands moved under `/valorant`: `stats`, `mmr` and `leaderboard`.
- 🍿 Movie commands moved under `/movie`. `/movie add` shows up to 10 results and a details
  card with poster, rating, runtime, director and cast; `/movie list` shows who added each
  movie; `/movie remove` suggests saved movies.
- 😀 `/emote` cleans up names automatically, and `/ping`, `/invite` and `/bot-stats` got a
  fresh look.
- 🏦 Daily interest stops at your bank cap.

### Fixed
- 🔇 `/mute` works again; leave the duration empty for the maximum (28 days).
- 🏆 The Valorant leaderboard no longer drops players when the Valorant API has a bad moment,
  and paging through MMR history works again.

## 1.2.0 - 2026-12-10

### Changed
- 🗂️ Related commands are grouped: `/bank balance`, `/bank deposit`, `/bank withdraw`,
  `/steal user`, `/steal status`, `/channel set`, `/emote steal` and more.

### Removed
- 🪓 The OSRS price, flip and decant commands, and their alerts.

## 1.1.0 - 2026-12-10

### New
- 📚 `/help` has a category menu, with an icon and description for each feature and how to
  use each command.

### Changed
- 🎨 Every bot message uses the same colours: green for done, red for errors, gold for
  warnings, blue for information. Errors are a short red card only you can see.
- 📝 Message logs show edits as Before and After with a jump link, deletes with their
  attachments, and joins with the account age.

## 1.0.0 - 2026-12-09

The rebuilt Butterbot: every command rewritten on a tested base.

### New
- 💳 Economy results show your wallet and bank before and after, with the change in green or
  red. `/balance` shows one card: wallet, bank with a capacity bar, net worth and streak.
- 🎲 Dice, slots and blackjack show the result first, then your balance and win record, and
  blackjack has a Play Again button.
- 🦹 Heists have a live lobby with the crew, the pot and the escape chance.
- 🏅 Leaderboards show medals for the top three and your own rank.

### Changed
- 📅 `/daily`, `/give`, `/steal`, mining and fishing show full breakdowns and progress bars.

### Removed
- 🗑️ The Steam game, reminder and AI chat commands.

## 0.8.0 - 2025-10-28

### New
- 💹 OSRS margin and flip finders, with alerts for items below their average price.
- 🎯 `/valorant stats` shows more detail, including each player's rank.

### Fixed
- 🕵️ Stealing no longer fails with a transaction error.

## 0.7.0 - 2025-09-19

### New
- 🪓 OSRS price checks and decanting.
- 💬 Most commands work in DMs.

## 0.6.0 - 2025-07-24

### New
- ⏰ `/remindme`, with a list and delete.
- 🏆 Leaderboards posted to a channel every night at midnight.
- 📝 A mod log channel for member and role changes.
- 🔔 A reminder before your daily streak runs out.

### Changed
- 🎮 Steam game posts reuse earlier notes.

## 0.5.0 - 2025-06-22

### New
- 😀 Steal an emote from another server.
- 🛠️ Patch notes.

### Changed
- 🕵️ Stealing was rebalanced.

## 0.4.0 - 2025-05-23

### New
- 🎯 A Valorant leaderboard.
- 🎬 Movie lists with more details.
- 🤖 An AI chat that replies when mentioned.
- 🔨 Tools that break, and stealing buffs.

## 0.3.0 - 2025-05-09

### New
- 💸 `/give` money to another player.
- 🦹 Heists with friends.
- 🎯 Valorant MMR history.
- 🧪 Buffs in the shop for mining and fishing.

### Changed
- 🧩 Mining and fishing ask for a colour captcha now and then, and level up 25% faster.

## 0.2.0 - 2025-05-04

### New
- 🃏 Blackjack.
- 📅 `/daily` rewards.
- 🕵️ Stealing from other players.
- 🛒 A shop and inventory.

### Changed
- ⏱️ Mining and fishing have cooldowns.

## 0.1.0 - 2025-04-30

The first Butterbot.

### New
- ⛏️ Mining and fishing, with XP.
- 🏦 A bank to deposit and withdraw.
- 🎲 `/roll` and `/slots`.
- 📊 Game stats.
