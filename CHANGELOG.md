# Changelog

What changed for players in each version of Butterbot, newest first. When the bot starts on
`main` with a version newer than the last one it announced, it posts it to every server's
patch notes channel; `/patchnotes` shows them all.

Each player-facing pull request adds a version at the top: the minor number goes up for
anything new or changed (1.4.0 → 1.5.0), the patch number for fix-only releases
(1.5.0 → 1.5.1). Sections are `New`, `Changed`, `Fixed` and `Removed`, one `- ` line per
change, with a one-line summary under the version for the list in `/patchnotes`.
Tests, refactors and other internal work aren't listed.

Versions 0.1.0 to 0.8.0 are the original bot (2025), summarised from its commits; 1.0.0 is
the rebuilt bot.

## 1.133.0 - 2027-01-02

Chips on the table show their value.

### Changed

- 🃏 The chips in your bet show their value, and the stacks run from 10 up to 500, in the
  same order as the chips below them.

## 1.132.0 - 2027-01-02

Easier to read on phones, a Next hand button, and chips you can take back.

### Changed

- 🃏 A finished hand stays on the table with its result until you press Next hand.
- Your bet sits on the table as a stack for each chip value: tap a stack to take a chip
  back.
- Clearer type on phones, chip values that fit their chips, and new buttons: Hit and
  Stand are bigger, and Double, Split and Fold sit under them.

## 1.131.0 - 2027-01-02

New chips, a new typeface, and every bet starts from nothing.

### Changed

- 🃏 Each hand's bet in the blackjack run starts at 0: tap chips to build it, then deal.
- New chip designs, a new typeface for the page's text, and card outlines on an empty
  table showing where the cards land.
- When the Activity shrinks to a corner window or a call tile, it shows just the table,
  sized to fit, and the page no longer shows a scroll bar.
- Opening the Activity shows a loading table that ticks off each step (connecting, signing
  in, dealing), and a Try again button if something goes wrong.

## 1.130.0 - 2027-01-02

Chips you bet now land on the table, and the leaderboard is easier to read.

### Changed

- 🃏 In the blackjack run, each chip you tap slides onto the betting spot on the table and
  stacks there, and your bet stays on the table while the hand is played.
- 🏆 Leaderboard places read "1.", "2.", with a line between the place and the name,
  and the scores line up on the right.

## 1.129.0 - 2027-01-02

The daily blackjack run has a real card table.

### Changed

- 🃏 The blackjack run in **/games** now plays on a card table: cards with suits are dealt
  in, the dealer's hidden card turns over at the end, and you bet by stacking chips
  (10, 25, 100, 500 or All in). It fits a phone too.
- The wallet, bank and daily streak are no longer shown on the games page.

## 1.128.0 - 2027-01-02

Butterbot's Activity has its first game: a daily blackjack run with leaderboards.

### New

- 🃏 **Daily blackjack run** in Butterbot's Activity (type **/games**): start with 1,000
  chips and play 5 hands. Everyone gets the same cards each day, so the most chips at the
  end wins. One run a day, new cards at midnight.
- 🏆 The Activity shows **Today** and **This week** leaderboards for your server (the
  week adds up your runs, so playing every day counts), with your streak of days played.
- When you finish, a card with your chips and place goes to the channel, with a
  **Play today's run** button for everyone else.

## 1.127.0 - 2027-01-02

A bet's card shows what each answer wins, not what it pays back.

### Changed

- 🎲 Each answer on a bet's card now shows how much every $1 on it would win, on top of
  getting the $1 back: $5,000 against $10,000 reads "wins **2x**" (it used to say
  "pays 3x", counting your own stake). An answer nobody has bet against says so.

## 1.126.0 - 2027-01-02

The button that settles a bet is now called Pick winner.

### Changed

- 🏆 Once betting closes, a bet's card has a **Pick winner** button (it was "Bet
  result"), and the card says who should press it. The panel it opens asks which
  answer won.
## 1.125.0 - 2027-01-02

Looking someone up on `/valorant leaderboard` shows their rank as it is now.

### Changed

- 🎯 `/valorant leaderboard name tag` gets the player's current rank when the saved one
  is more than a few minutes old, so their place and RR are up to date. Their newest
  games are saved next, within about 5 minutes, and then show in Games pied and the
  other boards.

## 1.124.0 - 2027-01-01

A settled bet shows what the winners won, not the whole pot.

### Changed

- 🎲 A settled bet now says how much the losing side bet and what each winner won
  from it ("3 winners shared the $5,000 bet on **Yes**: +$4,558, +$278, +$164").
  Before, it showed the whole pot, including the winners' own stakes, which came back
  to them anyway. Picking a result says the same before you confirm.

## 1.123.0 - 2027-01-01

Butterbot says hello when it joins a server, and `/help` has an invite button.

### New

- 👋 When Butterbot joins a server, it posts a welcome card: what it does, four commands
  to try first, and a note for mods that nothing is posted until they pick channels.
  **Set up channels** opens the notifications settings for mods, and **All commands**
  opens `/help` for anyone.

### Changed

- 📖 The `/help` overview has an **Add to your server** button and says how many servers
  Butterbot is in.

## 1.122.0 - 2027-01-01

`/daily`, `/balance` and other replies are split into parts, so they're easier to read.

### Changed

- 🎁 `/daily` is split into parts: what you got and your wallet, then your streak with
  when the next claim is and what it pays, then the lottery. Without a streak bonus it
  no longer shows a table that only repeats the reward.
- 🏦 `/balance` and `/bank` put your money first, then the interest, then your daily
  streak, with a line between each. The tip is at the bottom.
- ⛏️ `/fish` and `/mine` show your wallet right after the pay, then your level and tool
  after a gap. Without bonuses, the pay is on the same line as the find instead of a table.
- 🕵️ `/steal` shows both wallets first, then the odds and the cooldowns after a gap.
- 🎟️ The `/lottery` panel sets the last draw and past jackpots apart from tonight's
  activity, and heist results set apart who escaped and who got caught.

## 1.121.0 - 2027-01-01

`/valorant stats`, `/valorant mmr` and `/tft stats` say how to pick an account instead of opening a form.

### Changed

- 🎮 With no Riot account linked and no name typed, `/valorant stats`,
  `/valorant mmr` and `/tft stats` now show a private card instead of opening a form.
  It says how to type the Riot ID in the command (`/tft stats name:Sam tag:NA1`), or
  how to link yours once with `/link`. If you typed only the name or only the tag, it
  says which part is missing.

## 1.120.0 - 2027-01-01

No more bars on `/daily` and `/balance`.

### Changed

- 🔥 `/daily` shows your streak as a number, without the bar beside it.
- 🏦 `/balance` and `/bank` show your bank as "$600 / $1,000", without the bar under it.

## 1.119.0 - 2027-01-01

/stats: see how many times people tried to steal from you.

### Changed

- 🚨 `/stats` **Heists & steals** now has a part for steals against the player: how
  many times people tried to steal from them and when the last try was, what thieves
  took, and what caught thieves paid. It used to say "Robbed" for every try, even the
  ones where the thief was caught. The player's own heists and steals have their own
  part above it.

## 1.118.0 - 2027-01-01

Movies: your own movie board, with a menu and pages for each section.

### Changed

- 🎬 Anyone can run `/movies` to post their own movie board. Every board shows the same
  movies, ratings and comments. Posting again moves yours; other people's boards stay.
- ◀️ Now watching, To watch and Watched each have their own menu to open a movie, and
  **Previous** and **Next** once they have more than 5. On your own board they turn
  the page. On someone else's you get your own copy, so their board never moves.
- 🏠 The **Full list** button is gone, because the board shows every movie. A movie's
  card and the Add a movie search have **Home**, which takes you back to the pages you
  left.

## 1.117.0 - 2026-12-31

Movies: pages on the board, and a Full list that looks like it.

### Changed

- 🎬 The movie board shows 5 movies under To watch and 5 under Watched, with
  **Previous** and **Next** under each. **Next** opens your own copy of that list on
  page 2, so the board stays on page 1 for everyone else.
- 📋 The **Full list** shows 5 a page, each tab the way the board does: Now watching
  with who started it, To watch numbered with who added it, and Watched on one line
  with its date and score.
- ✂️ Very long movie titles and names are cut short on the board and the Full list,
  so a busy board always fits. A movie's card still shows the whole title.

## 1.116.0 - 2026-12-31

Movies: mark what you're watching right now.

### New

- ▶️ A movie's card has **Now watching**: anyone can press it, and the movie board
  shows it first, under **Now watching**, with who started it and when. **Stop
  watching** puts it back on To watch, and **Watched** takes it off for good.
  The Full list has a **Now watching** tab too, and Pick for tonight skips movies
  that are on now.

## 1.115.0 - 2026-12-31

`/bet start` opens a bet, `/bet list` shows the bets going on, and Add time.

### New

- 🎲 `/bet list` shows every bet going on in the server, just for you: its question,
  when betting closes (or that it's waiting for its result), the pot, what you have
  on it, and a **Jump to bet** button to its card.
- ⏱️ **Add time** in Manage bet keeps betting open longer: type the minutes (1 if
  empty), up to an hour from now and 3 hours after the bet opened. The card shows
  the new closing time.

### Changed

- 🎲 `/bet` is now **`/bet start`**: the same form for opening a bet.

## 1.114.0 - 2026-12-31

Bet cards follow the chat until the result is in, and list who bet.

### Changed

- 🎲 A bet's card moves back to the bottom of the chat once a few messages have
  pushed it up (at most every 30 seconds), while betting is open and while it waits
  for its result, so it doesn't get lost while people talk.
- 🎲 The card lists who's on each answer and how much, biggest first (up to 8 names,
  then "and N more"). Nobody is pinged.
- 🎲 Pressing your answer again opens "Add to Yes" with what you already have on it
  ("You have $1,000 on Yes"), and pressing the other answer is refused straight
  away, before the form.

## 1.113.0 - 2026-12-31

Bets: the result is posted at the bottom of the chat, and openers can bet too.

### Changed

- 🎲 When a bet's result is confirmed (or it's cancelled or given back), its card is
  sent again at the bottom of the chat and the old one is deleted, so everyone sees
  it. Nobody is pinged.
- 🎲 Whoever opened a bet can now bet on it. If they do, a mod with no money on it
  ends betting and picks the result.

## 1.112.0 - 2026-12-31

Economy balance: one work session at a time, a bigger lottery, better solo heists,
and fewer captchas.

### Changed

- ⛏️ `/mine` and `/fish` run one at a time: starting one ends the other session
  (unless it's waiting on its "Are you still there?" check: answer that first).
- ⛏️ Each right answer to the colour check in a row pushes the next one about 10
  presses further away, up to every 60-70 presses (it starts at every 20-30). It
  carries over to your next session; a wrong or unanswered check starts it over.
- 💎 The lottery jackpot now starts at **$250,000** (was $50,000), and tonight's is
  raised to it.
- 🦹 Heists: going alone now has a **40%** escape chance (was 30%). Each crew member
  betting $1,000+ adds 2%, still up to 48%.
- 🏦 Bank interest tops out at **$50,000** a night (a $10M bank). `/shop` says how
  long each bank upgrade takes to pay back, or that past the cap it only keeps more
  money safe.

## 1.111.0 - 2026-12-31

A tidier /daily, and pick how many free lottery tickets to use.

### Changed

- 📅 `/daily` puts the lottery in its own section under your streak: **+1 free
  ticket** with how many you now have saved, your tickets in tonight's draw, and
  "Tonight's lottery jackpot is …".
- 🎫 `/lottery`'s **Use free tickets** asks how many to use (all of them to start),
  and your own panel adds **Use amount…** between Use 1 free and Use all.

## 1.110.1 - 2026-12-31

Buttons and forms that fail now say so.

### Fixed

- When a button, menu or form fails, you now get a private "Something went wrong"
  instead of Discord's "This interaction failed", and it's reported to the bot's owner.

## 1.110.0 - 2026-12-31

Bets: the card moves to the bottom of the chat when betting closes; blackjack dealer stops after a bust.

### Changed

- 🎯 When betting closes, on time or ended early, the bet's card is sent again at the
  bottom of the chat (the old one is deleted), so everyone sees it closed and the
  opener sees Bet result. It closes right on time now, not up to 2 minutes later.

### Fixed

- 🃏 Blackjack: when you bust, the dealer no longer draws more cards. They only play
  while one of your hands is still in.

## 1.109.0 - 2026-12-31

Bets: clearer buttons for whoever runs the bet; /balance always shows money tips.

### Changed

- 🎯 A bet card's title says where it's at: **Bet started**, **Betting closed**, **Bet
  settled** or **Bet cancelled**.
- Bet tools is gone. **⚙️ Manage bet** has End betting now and Cancel bet. Once betting
  ends, **🏁 Bet result** takes the answers' place: whoever opened it (or a mod) picks
  the right answer, sees what it pays out, then Confirms (or goes Back; nothing is
  paid before Confirm).
- Once betting closes, the card says who should press Bet result.
- Your bet panels don't pile up: a new one replaces your last, and each "Bet placed"
  replaces the one before.
- Betting stays open **2 minutes** when the form's minutes are left empty (was 5).
- Pressing an answer with an empty wallet says so right away, with how to get money
  (/daily, /mine, /fish or your bank), instead of opening the amount form.
- 💡 Your own `/balance` and `/bank` always end with where to earn more (/daily when it's
  ready, /mine, /fish), not only when you're almost out of money.

## 1.108.0 - 2026-12-30

Bets: ask anything, let the server bet on it.

### New

- 🎯 **`/bet`**: a form asks for your question, its choices (Yes / No to start; write
  Win / Lose, names, up to 5) and how many minutes betting stays open (5 if empty).
  Anyone bets on a choice from the card, which shows what each choice pays right now
  ("pays 1.8x"). Then you (or a mod) open Bet tools to end
  betting early, post the right answer, or cancel the bet and give every stake back.
  The other choices' money goes to the winners, shared by how much each bet. You can't
  bet on a bet you opened, and someone with money on a bet can't settle it. A bet
  nobody settles within 6 hours is given back.

## 1.107.0 - 2026-12-30

Money commands point you to the next way to earn.

### Changed

- 💡 **`/balance` and `/bank` say where to find money** when you have almost none (under
  $2,000 in wallet and bank): claim `/daily` if it's ready, or earn with `/mine` or
  `/fish`.
- 💡 **`/daily` points to `/mine` and `/fish`** to earn more, also when it's already
  claimed for the day.
- 💡 **`/mine` and `/fish` remind you when `/daily` is ready** to claim.

## 1.106.0 - 2026-12-30

Headshot and body shot boards, and one menu to pick a Valorant board.

### New

- 🧠 **Headshot % and body shot % boards on `/valorant leaderboard`**, highest and
  lowest: a player's hits that landed on the head (or body) out of all their hits, for
  players with 20+ saved games, this act or all time. A player's lookup shows theirs.

### Changed

- 📋 **Pick a board from one menu** on `/valorant leaderboard` instead of rows of tabs:
  ranks, games pied, 4/20s, goose eggs, openers, MVPs and the shot boards are all in it.
  Older leaderboard posts still open the board they were on.

## 1.105.0 - 2026-12-30

Match MVPs and bottom frags on the Valorant leaderboard.

### New

- ⭐ **An MVPs tab on `/valorant leaderboard`** with three boards: **Match MVP** (the top
  combat score of all 10 players), **Bottom frag** (the lowest on their team) and **Last
  in lobby** (the lowest of all 10). Each is ranked by the share of a player's games, for
  players with 20+ saved games, this act or all time.
- 🔎 **A player's lookup** (`/valorant leaderboard name tag`) shows their MVP, bottom
  frag and last in lobby shares and places too.

### Changed

- 🤝 **Equal scores share a place in `/valorant stats`**: two players on the top score
  are both MVP (the next one is #3), the same as the new board. Places go by combat
  score, as the in-game scoreboard sorts.

## 1.104.0 - 2026-12-30

Explore someone else's stats without running the command yourself.

### Changed

- 🔍 **Press a button on someone else's `/valorant stats`, `/valorant mmr` or `/tft
  stats`** and you get your own private copy, opened on the tab, map, agent, comp or
  period you picked. Their screen stays as it is.
- 🏆 **The same goes for `/valorant leaderboard`, `/tft leaderboard`, `/leaderboard`,
  `/help` and `/patchnotes`**: someone else's button opens that page privately for you.

## 1.103.0 - 2026-12-30

`/emote copy` takes the emoji right in the command.

### Changed

- 😀 **`/emote copy` has `emoji`, `image` and `name` options, and no form.** Pick a custom
  emoji from the emoji button (or paste one or an image link) in `emoji`, or upload a file
  in `image`, and it goes straight to the moderators. No Nitro? Right-click a message
  with the emoji → Apps → **Copy emoji**.

## 1.102.0 - 2026-12-30

Emoji requests keep waiting through bot updates.

### Fixed

- 😀 **Emoji requests** no longer die when the bot restarts or updates: moderators can
  still approve or deny them for the whole day, and you still get a DM if nobody answers.

## 1.101.0 - 2026-12-30

Leaderboards, `/help` and `/patchnotes` keep working after the bot updates.

### Changed

- 🏆 **`/leaderboard`, `/valorant leaderboard` and `/tft leaderboard`** no longer grey out
  when the bot restarts or updates: their tabs, menus and pages keep working, and each
  click shows the latest standings.
- 📖 **`/help` and `/patchnotes`** keep working after a restart too.

## 1.100.0 - 2026-12-30

`/movies` and `/settings notifications`: two commands renamed.

### Changed

- 🎬 **`/movie board` is now `/movies`.** Boards already posted keep working.
- ⚙️ **`/notifications` is now `/settings notifications`** (mods). If your server changed who
  sees either command in Server Settings > Integrations, set it again on `/settings` and `/movies`.
- 😀 `/emote delete` closes after 5 minutes, like `/shop`: run it again for a fresh list.
- 🎵 The music player no longer greys out while paused when lots of other screens are open.

## 1.99.0 - 2026-12-30

Take your rating off a movie.

### New

- 🎬 **Edit rating** on a movie's card has a **None: remove my rating** choice, which takes
  your score and comment off. To remove only your comment, empty the comment box.

## 1.98.0 - 2026-12-30

Edit your movie note, one way to rate, and a way back to the list from a search.

### New

- 🎬 **Edit note** on a movie's card changes the note you wrote when you added it, or
  **Add note** if you left it empty. Only whoever added the movie sees it.
- 🎬 **Movie list** on a movie search goes back to the server's list.

### Changed

- 🎬 A movie's card has one way to rate: **Rate & comment** (**Edit rating** once you
  have). Its form has your score picked already, so changing just the score is one pick.
  The rating menu on the card is gone.

## 1.97.0 - 2026-12-30

Say something about a movie when you add it or rate it.

### New

- 🎬 Saving a movie to the server's list asks for a short note on why to watch it
  (optional). It shows under "Added by" on the movie's card.
- 🎬 **Rate & comment** on a movie's card: pick a score and write a short comment
  (optional). Comments show under each rating. Press **Edit comment** to change yours,
  or empty it to remove it. The rating menu still changes just your score.

## 1.96.0 - 2026-12-30

Pick your song from a list, and music can be heard now.

### Changed

- 🎵 `/play` a song name shows you a list of results to pick from, with their exact
  names, uploaders and lengths. Each pick is queued, and you can pick more than one.
  Results come from SoundCloud, or YouTube when SoundCloud has nothing playable.
- 🎵 `/play` takes SoundCloud links too. Links skip the list and are queued at once.
- 🎵 The music starts at 50% volume.

### Fixed

- 🎵 Songs can be heard now: the bot's voice was sent encrypted in a way Discord's apps
  couldn't play.

## 1.95.0 - 2026-12-29

Music! Play songs from YouTube in a voice channel.

### New

- 🎵 `/play` a song name or a YouTube link in your voice channel. A player panel shows
  the song playing with its timer, who queued it, the volume and what's up next, with
  Pause, Skip, Stop, volume and Add song buttons. When YouTube won't answer the bot,
  a song name is looked up on SoundCloud instead, and the player says so.
- 🎵 Anyone in the voice channel can add songs, pause and change the volume. Whoever
  queued a song (or a mod) can skip it, and mods can stop the music. Up to 50 songs
  queued, 10 each, songs up to 15 minutes. The bot leaves after 3 quiet minutes.
- 🎵 `/music` shows the player again at the bottom of the chat.

## 1.94.0 - 2026-12-29

Butterbot's status changes every few minutes.

### Changed

- 💬 The status under Butterbot's name now rotates every 3 minutes: how to get started
  (`/help`), how many servers it's in, tonight's lottery jackpot, and the current version.

## 1.93.1 - 2026-12-29

Lottery winners stop getting pinged.

### Fixed

- 🎟️ The `/lottery` panel no longer pings the winners it names each time it updates
  (tickets bought, the nightly draw, a bot restart).
- 🎟️ A panel keeps updating after a brief Discord outage, instead of stopping for good.

## 1.93.0 - 2026-12-28

The lottery panel stays live.

### Changed

- 🎟️ The `/lottery` panel keeps updating for good, instead of freezing after 15 quiet
  minutes. It even picks up again after the bot restarts and after the nightly draw,
  without anyone clicking it.

## 1.92.0 - 2026-12-28

A movie board for the whole server: add movies, rate them, mark them watched, pick one for tonight.

### New

- 🎬 Mods post the server's **movie board** with `/movie board`. It shows what's to watch
  and what was watched lately, and keeps itself up to date.
- ➕ Anyone can add a movie with the board's **Add a movie** button. Typing "shadows edge"
  also finds *The Shadow's Edge*, and if a movie still isn't found you can paste its IMDb link.
  Mistyped? **Search again** right there.
- ⭐ Open any movie from the board's menu to see its poster and plot and rate it out of
  10. Its card shows everyone's scores, and the board shows the server's average.
- ✅ Whoever added a movie, or a mod, marks it **Watched** (and can fix the date).
- 🎲 **Pick for tonight** posts a random movie nobody has watched, with **Reroll**.
- 📋 **Full list** shows every movie in To watch and Watched tabs.

### Changed

- Removing a movie is the **Remove** button on its card: whoever added it can remove it
  until it's watched, mods any time.

- Opening a private panel again (the lottery's buttons, `/notifications`, `/link`,
  `/equip`, the steal panel and more) replaces your last one instead of piling them up.

### Removed

- `/movie add`, `/movie list` and `/movie remove`: the movie board does all three.

## 1.91.0 - 2026-12-26

First bloods and first deaths on the Valorant leaderboard.

### New

- 🩸 `/valorant leaderboard` has an **Openers** tab: who gets the most first bloods, or
  switch to first deaths, this act or all time. It shows each player's count out of their
  rounds (412/2,950) and ranks by the share (14.0%), so playing more doesn't mean a
  higher place. You need 20 saved games to be on it.
- Looking yourself up on the leaderboard shows your first-blood and first-death share
  and place.

## 1.90.0 - 2026-12-26

/valorant matchup is gone.

### Removed

- 🗺️ `/valorant matchup` is removed. Checked on thousands of past games, nothing known
  before a match (records, maps, agents, duos) called winners better than a coin flip:
  Competitive matchmaking evens it out. Your stats and leaderboards are unchanged.

## 1.89.0 - 2026-12-26

/valorant matchup's win chance is calibrated.

### Changed

- 🔮 `/valorant matchup`'s win chance now sits close to 50% (usually 49-51%). Checked on
  past games, the old wider numbers (41-58%) claimed more than records can tell before a
  match; the new ones match how those games went. It still calls about 51% of games right.

## 1.88.2 - 2026-12-26

/valorant matchup works with five players.

### Fixed

- 🗺️ `/valorant matchup` works with all five players picked. The agent menus list names
  without faces (Discord refused the panel with five menus of them); the report still
  shows each agent's face.

## 1.88.1 - 2026-12-26

Panels keep working after a slow click.

### Fixed

- 🔧 When Discord said "This interaction failed" on a menu or button, the panel stopped
  answering after that. It now shows your pick anyway and keeps working.

## 1.88.0 - 2026-12-26

/valorant matchup: a rough win prediction for any lineup.

### New

- 🗺️ `/valorant matchup` opens a panel: pick up to five saved players, the map and agents from menus,
  then **Show report**. On top is a rough **prediction** of your win chance, with how often
  it was right on past games (about 51%: Competitive games are matched close to 50/50) and
  which record each player counted as. Below it are everyone's records for what you picked
  (that map, that agent, a better agent there) and how you do together.

## 1.87.0 - 2026-12-26

Buttons instead of links, and a one-tap daily claim.

### New

- 🔥 The streak reminder DM has a **Claim daily** button: one tap keeps your streak.

### Changed

- 💌 `/invite` has an **Add to server** button instead of a link in the text.
- 🎯 `/valorant mmr` has a **Tracker.gg** button beside Refresh, like `/valorant stats`.
- ⛏️ `/mine` or `/fish` while you're already working has a **Jump to session** button.
- 📝 Edited messages in the mod log have a **Jump to message** button.

## 1.86.1 - 2026-12-25

Goose eggs count only played-out games.

### Fixed

- A 🥚 goose egg now needs 0 kills and at least 10 deaths, so a game you left early
  or one cut short by a surrender no longer counts.

## 1.86.0 - 2026-12-25

4/20s and goose eggs on the Valorant leaderboard.

### New

- `/valorant leaderboard` has two new tabs beside Games pied, each for this act or all
  time: 🌿 4/20s (your score hit 4 kills, 20 deaths at any point, with an Exact column
  for games that ended on it) and 🥚 Goose eggs (games you ended with 0 kills).
- `/valorant stats` and a player's leaderboard card show your 4/20s and goose eggs, once
  you have one.

## 1.85.0 - 2026-12-25

Cleaner leaderboard rows.

### Changed

- The Valorant and TFT leaderboards (and their nightly posts) and the Games pied tab no
  longer put 🥇🥈🥉 behind the top three: the place is already at the start of each row.
- The Games pied tab no longer shows when each player was last pied, so every row fits
  on one line on a phone. `/valorant stats` still shows your last π game.

## 1.84.0 - 2026-12-25

Full names on the leaderboards, and exact π games.

### New

- Games pied counts **exact π games**, ones that ended on 3 kills, 14 deaths: an Exact
  column on the `/valorant leaderboard` Games pied tab (this act and all time),
  "🎯 1 ended 3/14" beside Games pied in `/valorant stats`, and an "Ended 3/14" line on a
  leaderboard name lookup.

### Changed

- Leaderboards show every player's full name and tag, never cut short: the place, rank
  and score come first, then the name. Ranks are shortened to fit ("Asc 2", "Dia 3",
  "Plat II"). This covers the Valorant and TFT leaderboards and the nightly posts.

## 1.83.2 - 2026-12-25

Leaderboard players' games are saved sooner.

### Fixed

- Valorant leaderboard players' games are saved in the background within minutes to a
  few hours of being played, instead of up to 6 hours later, and a player new to the
  leaderboard has their older games saved from the first few minutes, so Games pied and
  `/valorant stats` catch up sooner.

## 1.83.1 - 2026-12-25

Games pied opens without the wait.

### Fixed

- The Games pied tab on `/valorant leaderboard` opens straight away: the bot reads newly
  saved games in the background instead of when you click, and no longer reads every
  game again after an update.

## 1.83.0 - 2026-12-24

Clearer loading text, names spelled as in Riot, quicker lookups after an update.

### Changed

- While `/valorant stats` loads, it says which games it's reading: "Reading the match
  list for this act…", "…for the last 7 days…", "…for all stored matches…", then
  "Loading the games for this act…".
- Valorant names are spelled as Riot writes them ("HeyGMoney", not "heygmoney") in name
  suggestions and on the leaderboard. Players fill in as they're looked up or as ranks
  update.
- Ranks and match lists looked up just before a bot update are kept through it, so the
  first lookups after an update come back faster.

## 1.82.0 - 2026-12-24

Looking up one player on `/valorant leaderboard` shows more.

### Changed

- `/valorant leaderboard name tag` shows the player's place, rank and RR beside their rank's
  emblem, and how many games they've pied this act and all time (with their place).
- Its Tracker.gg button is now a **Stats** button: anyone can press it to open that
  player's `/valorant stats`.

## 1.81.1 - 2026-12-24

`/mine` and `/fish` name what you found.

### Fixed

- The pay table in `/mine` and `/fish` starts with what you found ("Coal", "Cod")
  instead of "Catch", which didn't fit mining.

## 1.81.0 - 2026-12-24

Easier-to-read replies on phones.

### Changed

- `/fish`, `/mine`, `/daily`, `/give`, `/steal`, shop purchases, `/mute` and game results
  put each fact on one line ("💰 Wallet • $358,754") instead of a heading over its value,
  so they're about half as tall on a phone.
- `/fish`, `/mine` and `/daily` add up your pay in a small table: catch, bonuses, total.
- The name and time at the top and bottom of these replies are gone: Discord already
  shows who used the command and when.

## 1.80.0 - 2026-12-24

`/valorant stats` in the new look.

### Changed

- `/valorant stats` has the same top as the other stats screens: your name, the tab and
  period, then your rank and games beside your rank's emblem. Tables, icons and buttons
  are where they were.
- Notes on where the numbers come from (API busy, games still downloading) sit at the
  bottom of every tab.

## 1.79.0 - 2026-12-24

`/tft stats` in the new look.

### Changed

- ♟️ Every `/tft stats` page starts with the player, the page and their rank, like `/stats`.
- 🔁 The Overview keeps most played and best comp together under one heading.

## 1.78.0 - 2026-12-24

A new look for `/stats`.

### Changed

- 📊 Every `/stats` page starts with whose stats they are and the headline numbers beside their avatar.
- 🎲 Games shows Roll, Slots and Blackjack side by side in one table: played, won and net.
- ⛏️ Work shows Mining and Fishing side by side, with each one's XP and tool under it.
- 🦹 Heists & steals puts both in one table, with who robbed you and the thieves you caught under it.

## 1.77.0 - 2026-12-24

`/help` fits a phone, and pictures describe themselves.

### Changed

- 📖 Each category on the `/help` overview fits on one line, even on a phone.
- 🖼️ Every picture on the bot's screens (avatars, rank emblems, movie posters) now has a description for screen readers.

## 1.76.0 - 2026-12-24

A shorter, easier `/help`.

### Changed

- 📖 `/help` lists each command on one line, so every category fits without scrolling. A command's options show as you type it.
- 🚀 "New here? Start with this" is now at the top of the `/help` overview, and the right-click menus are listed there too.

## 1.75.1 - 2026-12-24

Renamed Valorant players stay on the leaderboard.

### Fixed

- 🏆 A Valorant player who changes their Riot name keeps their place on the rank leaderboard, under the new name, instead of dropping off it.

## 1.75.0 - 2026-12-24

Link your Riot account and stop typing your name and tag.

### New

- 🔗 `/link name tag` links your Riot account. `/valorant stats`, `/valorant mmr` and `/tft stats` then show it when you leave the name out. `/link` on its own shows your link, with Unlink.
- 📝 Leave the name out without a link, or type only half of it, and a short form asks for it. Tick "Save as my account" to link it at the same time.
- 🖱️ Right-click someone, Apps, **Valorant stats** to see their linked account.
- 👤 `/profile` shows a linked player's Valorant and TFT rank, with buttons to open their stats.

### Changed

- If you change your Riot name, your link follows you.

## 1.74.1 - 2026-12-24

A small fix to `/tft stats` Units.

### Fixed

- 🛡️ `/tft stats` Units shows "-" for a unit that never reached 3 stars, instead of a blank.

## 1.74.0 - 2026-12-24

`/tft stats`, `/valorant mmr` and the rank leaderboards get the new look.

### Changed

- 🧩 `/tft stats` Overview shows your rank in boxes, your average place, top 4 and wins in a lined-up table, your last 10 places as numbers and every place as bars (top 4 green, the rest red on desktop), then your most played comp and unit.
- 📜 TFT Matches and a comp's games are one lined-up row a game (place, top trait, level) after its medal; Comps shows each comp's games, average, top 4 and wins in boxes; Units is a table with the most built items under it.
- 🎯 `/valorant mmr` lists RR per match as rows: ✅/❌, the RR, the map and the rank it left you on, with the RR change and record in boxes.
- 🏆 The Valorant and TFT rank leaderboards are lined-up rows after each player's rank icon, with 🥇🥈🥉 for the top three, and fit a phone.
- π The Games pied tab is lined up the same way: rank icon, place, player and games pied, then when they last got pied.

## 1.73.0 - 2026-12-24

A new look for `/valorant stats`: values in boxes and stats in lined-up tables.

### Changed

- 📊 `/valorant stats` Overview shows your record, K/D/A, ACS, ADR and headshots in one lined-up table, and your rank in boxes. Last 10 games is your record (no more ten squares), with your longest streaks on their own line, and Most played and Best show games, win % and ACS.
- 🩸 Playstyle shows openers, the people you play with and rounds as tables, with bars for rounds won by buy.
- 📜 Matches is one lined-up row a game, with ✅/❌ (like `/valorant mmr`) and your agent's face in front: map, score, K/D/A, ACS and place.
- 🎮 Last game starts with the result ("Victory 13-10") on a green or red card and your line in boxes, then a lined-up row per player with their agent's face in front, and each player's rank and first bloods under the team.
- 🗺️ Maps and Agents are one table each (games, win rate, KD, ACS; maps green and red on desktop, agents with their faces) under your best and most played (with agent faces); a map's or agent's own page uses the same tables.
- 🔫 Weapons shows each gun's kills in a box.
- 📱 Every table fits a phone or a thread without wrapping.

## 1.72.0 - 2026-12-24

Shorter `/valorant stats` and `/leaderboard` overviews that fit on one screen.

### New

- 🩸 `/valorant stats` has a **Playstyle** tab with your openers, party and lobby, and rounds, so the Overview fits on one screen. Matches moved to the second row of buttons.

### Changed

- 🏆 The `/leaderboard` overview shows each board on one line; what each board ranks is in the menu and on the board's own page.
- Leaderboards and `/profile` separate a name and its score with "•", like the rest of the bot.

## 1.71.0 - 2026-12-24

TFT rank emblems, older Valorant games downloaded in full, when you were last pied, and tied places on `/leaderboard`.

### New

- 🏅 TFT ranks show their emblem beside them on `/tft stats`, the TFT leaderboard and its player lookup.
- π **Games pied** on the leaderboard and in `/valorant stats` says when each player was last pied ("3 days ago").
- 📥 Every hour the bot downloads a few of leaderboard players' older games in full, so older acts get rounds, guns and Games pied too.

### Changed

- 🏆 On `/leaderboard`'s boards (money, levels, streaks...), players with the same score share a place, and your rank shows the shared place too.

### Fixed

- 📝 `/valorant stats` no longer lists the same game count twice in its footer: rounds, guns, π, trades and buys share one note when they come from the same games.
- π **Games pied → All time** counts from its oldest game with full data, and says older games count once they're downloaded in full.

## 1.70.1 - 2026-12-24

All-time Valorant numbers say when they start counting.

### Fixed

- π **Games pied → All time** shows the date it counts games from (when the bot's tracking of leaderboard players starts).
- 📅 `/valorant stats` with **All stored matches** shows the date of the oldest game HenrikDev has, so totals across acts say where they start.

## 1.70.0 - 2026-12-24

Games pied for this act or all time, tied players share a place, and Games pied opens straight away.

### New

- π The leaderboard's **Games pied** tab has **This act** and **All time**: it opens on this act. All time counts the games saved round by round, from this act on: older acts only have end-of-game stats.
- 📥 The bot now reads further back through leaderboard players' games every 6 hours, so more of this act's games count for Games pied.
- 📝 `/valorant stats` says which games its π, trades, buys and spike sites come from, and on **All stored matches** that older acts only have end-of-game stats.
- ✂️ Shorter notes and footers on the Valorant screens.

### Fixed

- 🏅 On the Valorant, Games pied and TFT leaderboards, players with the same score share a place (🥇 🥈 🥈 🥉), and the next score takes the next number.
- π The leaderboard's **Games pied** tab no longer pauses for a few seconds before showing the board.

## 1.69.1 - 2026-12-23

Pick a title straight from `/equip`'s menu.

### Fixed

- 🏷️ `/equip`'s menu now lists your titles too (and "No title"), so you can pick one without opening the Title tab.

## 1.69.0 - 2026-12-23

Copy an emoji from any message, a form for `/emote copy`, and titles move into `/equip`.

### Changed

- 😀 `/emote copy` is now a form: paste an emoji or an image link, or upload an image, and name it if you like. No Nitro? Right-click an emoji in chat → Copy Link and paste that.
- 🏷️ `/equip` has a **Title** tab for the title next to your name, beside the Tools tab. It opens on Title when you have titles but no tools to change.

### New

- 😀 Right-click a message with a custom emoji (in its text or reactions), then **Apps** → **Copy emoji** to ask for it here, no Nitro needed. With several, pick which one.

### Removed

- `/title`: choose your title in `/equip` → Title instead.

## 1.68.0 - 2026-12-23

Right-click a member for their profile, stats, or to give them money.

### New

- 🖱️ Right-click a member (or tap their name on a phone), then **Apps**: **View profile**, **Stats** and **Give money** (a form for the amount; more than half your wallet still asks first). Mods also get **Mute**, with a duration menu and a reason.

## 1.67.0 - 2026-12-23

A safer `/give`, a `/mute` duration menu, `/balance` as a card, and finding yourself on the TFT board.

### Changed

- 💰 `/give` asks first before sending more than half your wallet (Give or Cancel), so a slip with "all" doesn't hand everything over.
- 💰 `/balance` is now a card with your wallet, bank, net worth, daily streak and tonight's interest, with Deposit and Withdraw buttons under your own.
- 🔇 `/mute` picks its duration from a menu (5 minutes up to 28 days) instead of a number of minutes. Leave it empty for 1 hour, as before.

### New

- 🧩 `/tft leaderboard name tag` shows one player's place, rank and LP, like `/valorant leaderboard`.

## 1.66.0 - 2026-12-23

The Games pied footer shows how many of the leaderboard's games are read.

### Changed

- π The Games pied tab on `/valorant leaderboard` now says how many of the leaderboard players' games it has read, out of every game the bot knows they played (for example "Read 875/901 games from leaderboard players"), or "Read all" once it has them all.
- π Every 6 hours the bot also downloads up to 20 of the leaderboard players' older games, once their recent ones are saved, so Games pied slowly fills in games from before the last two weeks.

## 1.65.0 - 2026-12-23

Agent, rank and gun icons in Valorant.

### New

- 🎯 Valorant cards show icons: agent faces in Matches, the game menu, the Agents tab, Most played and the scoreboard; rank badges on the leaderboard, the scoreboard, average ranks and `/valorant mmr`; gun icons on the Weapons tab.

## 1.64.1 - 2026-12-23

Games pied shows its count out of every saved game.

### Fixed

- π The Games pied footer shows the games counted out of all saved games, like "Counted from 867/924 saved games", to match `/bot-stats`. Games without anyone from the leaderboard in them can't hold a π game, so they aren't counted.

## 1.64.0 - 2026-12-23

Games pied says what it counted.

### Changed

- π The Games pied tab on `/valorant leaderboard` now says how many saved games it counted, and how many recent games are still being saved.

## 1.63.0 - 2026-12-23

Games pied keeps up by itself.

### Changed

- 📈 Every 6 hours the bot now saves new games for everyone on the Valorant leaderboard, so Games pied stays current and `/valorant stats` has their games ready, without anyone looking them up first.

## 1.62.0 - 2026-12-23

Games pied leaderboard.

### New

- π `/valorant leaderboard` has a Games pied tab: everyone on the leaderboard who's been pied, most π games first, from every game the bot has saved for them.

## 1.61.1 - 2026-12-23

Clearer π games line.

### Fixed

- π The `/valorant stats` Overview line now reads like the others: "Games pied • 6 • 1.9% chance to pi".

## 1.61.0 - 2026-12-23

π games in `/valorant stats`.

### New

- π `/valorant stats` counts your π games: any game where your score hit 3 kills and 14 deaths, even if you climbed out of it. The total is on the Overview, and each one is marked π in Matches.

## 1.60.0 - 2026-12-22

Emoji requests and `/emote delete` are cards.

### Changed

- 😀 `/emote copy` requests and `/emote delete` use the card style.

### Fixed

- 😀 Two moderators approving the same emoji request at once can no longer add it twice.

## 1.59.0 - 2026-12-22

`/title` and `/equip` show what you have on, and stay open after a pick.

### Changed

- 🏷️ `/title` shows which title you have on, and you can switch again without rerunning it.
- 🛠️ `/equip` lists your equipped pickaxe and fishing rod, and stays open so you can equip both in one go.

## 1.58.0 - 2026-12-22

The heist lobby and its results are cards.

### Changed

- 💰 The `/heist` lobby and results use the card style; the lobby greys out if the bot restarts mid-countdown (bets are refunded, as before).

## 1.57.0 - 2026-12-22

Patch notes are cards now, in `/patchnotes` and in the patch notes channel.

### Changed

- 🛠️ `/patchnotes` and new-version posts use the same card style as the rest of Butterbot.

## 1.56.0 - 2026-12-22

`/invite` works anywhere, and a quick `/mute` is an hour.

### Changed
- `/invite` works in DMs and from the Butterbot app too, not only in servers.
- `/mute` without a duration mutes for 1 hour instead of 28 days. You can still give up to 28 days.

## 1.55.0 - 2026-12-22

`/movie add` gets the new look.

### Changed
- `/movie add` shows its results and the movie you pick as cards, with the poster beside the title and the menu inside the card.

### Fixed
- Picking a movie no longer fails when the movie database is slow, and a failed lookup says why in plain words.
- Two people removing the same movie at once: the second is told it's already off the list.
- `/unmute` on someone who isn't muted says so.

## 1.54.3 - 2026-12-19

Small `/stats` and `/leaderboard` fixes.

### Fixed
- `/stats`: clicking two tabs quickly always shows the page of the tab that's lit.
- `/leaderboard`: picking another board and pressing Next right away no longer fails.
- `/stats` Games page says "Games net", and that Gambling profit on `/leaderboard` also counts heists and the lottery, so the two numbers no longer look like they disagree.
- `/stats` Lottery page shows your last jackpot's date in your own time zone.
- `/stats` on a bot says bots don't have stats, like `/profile`.

## 1.54.2 - 2026-12-19

Small TFT fixes.

### Fixed
- `/tft stats` without a region looks in the player's own region once they've been looked up, instead of always NA.
- `/tft stats`: the comp and game menus sit inside the card, like Valorant's.
- Two people looking up the same TFT player at once no longer download the same games twice.
- TFT name and tag suggestions work when you type `@` or `#` first.

## 1.54.1 - 2026-12-19

Small Valorant fixes.

### Fixed
- `/valorant stats`: the map, agent and game menus sit inside the card, like `/valorant mmr`'s, and the Matches tab has its own icon.
- `/valorant leaderboard` with a name and tag shows a card like the rest of Valorant, and finds the player when you type `@name`.
- A `/valorant stats` screen no longer stops answering when you click a tab just as its games finish loading.

## 1.54.0 - 2026-12-19

The nightly posts look like the rest of the bot.

### Changed
- The nightly leaderboards, the Valorant and TFT boards, the lottery draw and the interest post are cards now, like `/leaderboard` and the other commands.
- The Valorant and TFT boards say when their ranks were last updated.
- `/leaderboard` shows the same cards as the nightly post, with your rank and when it was updated.
- Picking a board or a page on an older leaderboard post turns it into the new card.
- `/notifications` examples show these posts as they'll look.

### Fixed
- The Lottery winnings board has its own title instead of "Leaderboard".

## 1.53.2 - 2026-12-19

Live boards stay current, and the nightly interest post says more.

### Fixed
- The `/lottery` panel no longer shows older numbers when several people buy at once.
- A `/lottery` panel posted before a restart shows the latest numbers as soon as anyone presses a button on it.
- Bank interest is still paid on a night the bot was offline at midnight, once it's back.
- The "Gambling profit" board says "Nobody's up yet" instead of giving first place to a loss.

### Changed
- The nightly interest post shows how much was paid, at what rate, and who earned the most, and is skipped on a night no bank earned.

## 1.53.1 - 2026-12-18

Fixes for commands and buttons pressed twice at once.

### Fixed
- Sending `/mine` or `/fish` twice quickly no longer opens two work sessions.
- Double-clicking Roll again or Spin again plays one game, not two on the same message.

## 1.53.0 - 2026-12-18

Records, counts and `/notifications` read the same way everywhere.

### Changed
- Every win/loss record is written one way: `5W-3L`, with `-1D` added only when there were draws (Valorant, `/stats`, roll, slots, blackjack).
- Counts say "1 ticket" or "3 tickets" instead of "ticket(s)", across streaks, lottery, leaderboards and `/player`.
- `/notifications` says "On · #channel" or "Off", with grey buttons; only a notification whose channel was deleted stays red.
- `/valorant stats` shows your record under the Last 10 squares, so you don't have to count them.
- Valorant scoreboards show the key (➤, #, 🩸, 💀) and the rounds played at the top, next to the result.

### Fixed
- Cards with a picture (`/stats`, `/bot-stats`, `/valorant stats`) no longer leave a gap under a short title: the first lines sit beside the picture.
- `/bot-stats` titles say "Butterbot".

## 1.52.0 - 2026-12-18

`/movie list` and `/steal` get the new look.

### Changed
- `/movie list` is a card. A list that fits on one page has no Previous/Next buttons.
- `/steal` (with nobody picked) is a card: the rules, your wallet and who's protected, with the target menu inside it. Picking someone shows the odds as three short lines, with Steal and Back under the card.
- The "Protected players" list under a steal result is a card too.

### Fixed
- The protected players list now names the right option: `/steal user:`.

## 1.51.0 - 2026-12-18

`/bank` and `/stats` get the new look.

### Changed
- `/bank` is one card with your avatar beside it: wallet, bank and tonight's interest on a line each, with Deposit and Withdraw under the card. Looking at someone else's bank shows the same card without the buttons.
- `/stats` is a card with whose stats they are at the top and the pages as tabs under it. Each game, job and record is a short block of lines instead of boxes side by side, so nothing gets squeezed on phones.
- Win and loss counts read "6W-4L", and Records groups your streaks and play into two blocks.

## 1.50.0 - 2026-12-18

`/valorant leaderboard` and `/tft leaderboard` get the new look.

### Changed
- `/valorant leaderboard` and `/tft leaderboard` are cards. Each row is one short line (name, rank, RR or LP) that no longer wraps on phones, and the footer says when ranks were last updated.
- Previous and Next only show when the leaderboard has more than one page.
- The nightly leaderboard posts use the same shorter rows.

## 1.49.0 - 2026-12-18

`/profile`, blackjack and the lottery panels get the new look.

### Changed
- `/profile` is one card with your avatar beside your name. Each work level says how far you are to the next one, and the card no longer shows your user id.
- Blackjack shows the table as a card with the moves on two rows under it. A move you can't make right now is grey. The result card keeps your hands, the dealer's hand and your wallet together, with no gap.
- The lottery panels are cards. The Buy buttons show the price ("Buy 10 · $10,000"), and **Buy…** is now **Buy amount…**.
- The lottery panel's ticket counts now match: the jackpot counts the tickets that were bought, and **Tonight** shows how many of the tickets were free. **Past jackpots** dates show in your own time zone.
- `/player` (owner tool) shows "Level 10, 0% of the way to 11" and no longer shows the raw user id.

### Fixed
- Names and roles in the new-style cards no longer ping anyone.

## 1.48.0 - 2026-12-18

`/tft stats` gets the new look, a Last game button and a Refresh button.

### New
- **Last game** on `/tft stats` opens your newest game's board: every player's place, comp and units with items. The card is green for a top 4 finish and red below it.
- **Refresh** looks the player up again for new games and their rank, without running the command again. One player can be refreshed every 2 minutes.

### Changed
- `/tft stats` shows each tab as a card with its buttons under it, like `/valorant stats`. The tactics.tools link is its own button instead of the heading.
- A game's board (from **Matches** or **Last game**) puts each player's units in smaller text under their comp, so the board is easier to read on a phone.

## 1.47.0 - 2026-12-18

The `/valorant stats` Weapons tab shows your total kills and each gun's rounds won and lost.

### Changed
- The **Weapons** tab starts with your total kills, so each gun's % reads as its share of them. A map's **Top guns** shows that map's total too.
- Under each gun, a small line shows the rounds it was your main gun and how they went: "Main gun in 200 rounds • 104W-96L (52% won)".
- Each gun takes two short lines instead of one long one, so the tab is easier to read on a phone.

## 1.46.3 - 2026-12-16

Charts and scoreboards are easier to read, in light mode and on phones.

### Fixed
- **Every place** on `/tft stats` shows each game as 🟦 instead of ⬜. In Discord's light theme the white boxes looked empty, so the chart read upside down.
- A draw in the `/valorant stats` **Last 10** row is 🟨 instead of ⬜, which was hard to see in light mode.
- The `/valorant mmr` chart has bigger, brighter labels (ranks, RR, game numbers) and is a narrower picture, so the labels stay readable on a phone.
- A scoreboard from `/valorant stats` (Last game, Matches) says how the game went for you: "**Defeat 11-13** • you were 🔵 Blue" instead of only which team won, and its card takes your team's colour.

## 1.46.2 - 2026-12-16

`/valorant mmr` after placements counts RR from your new rank.

### Fixed
- After finishing placements, `/valorant mmr` measured RR from last act's rank, so a placement into a lower rank showed as a big RR loss. It now starts from the rank placements gave you.
- The game that finished your placements (or started a new act) counts as a placement game, not a draw.
- Placement games show their result with no RR under RR per match (❌ - for a loss), since they don't win or lose RR.

## 1.46.1 - 2026-12-16

A lottery panel posted before a bot restart updates again when it's used.

### Fixed
- After the bot restarted, an older `/lottery` panel's buttons still worked but the panel itself never showed the new tickets or jackpot. Using one now brings it back: it updates right away and closes after 15 quiet minutes, like a new one.

## 1.46.0 - 2026-12-16

Panels you look through keep working until the bot restarts, then grey out.

### Changed
- The buttons and menus on panels you look through no longer stop after a few minutes: `/help`, `/stats`, `/valorant stats`, `/valorant mmr`, `/tft stats`, `/patchnotes`, `/bot-stats`, `/emote delete`, and every leaderboard and movie list. They keep working until the bot restarts.
- Games, bets, `/bank`, `/shop` and private panels (`/notifications`, `/player`, your lottery tickets) keep their timers.

### Fixed
- When the bot restarts, every open panel's buttons grey out, instead of still looking usable and failing with "This interaction failed".
- `/bank`, `/player`, `/stats`, `/bot-stats` and `/emote delete` grey out their buttons when they're done, like every other panel, instead of removing them.

## 1.45.0 - 2026-12-16

`/valorant stats` has a new look, a card per team on scoreboards, and a Refresh button.

### Changed
- `/valorant stats` shows each tab as one card with the rank icon beside the name, and its buttons under it.
- Scoreboards (Last game, and any game opened from Matches) show the result, then a card per team in its colour, then your game. They also say when the game was played, in your own time.
- `/valorant mmr`'s Refresh button moved under the card, like on `/valorant stats`; the time menu stays inside.

### New
- A **Refresh** button on `/valorant stats` reads the player's match list and rank again and loads any new games. Each player can be refreshed once every 2 minutes, whoever presses it.

### Fixed
- `/valorant mmr` no longer counts placement games as draws. They show as 🎯, with their win or loss when the bot has the game saved, and they no longer throw off the RR change or the chart.

## 1.44.0 - 2026-12-15

`/valorant mmr` is one card, with a time menu and a Refresh button.

### Changed
- `/valorant mmr` is one card: rank, RR over the period, the chart and RR per match together, instead of pages.
- Switch the time (8 hours, 24 hours, 7 days, 30 days) from a menu on the card, without running the command again.

### New
- A **Refresh** button on `/valorant mmr` looks the player up again. To spare the Valorant API, each player can be refreshed once every 2 minutes, whoever presses it.

## 1.43.0 - 2026-12-15

`/shop` and `/notifications` put a button beside each row.

### Changed
- `/shop` opens on an overview of its categories, each showing how many items you can buy, own or have yet to unlock. Open one to buy.
- Every shop item has its own Buy button beside it (greyed out when it's owned, locked or too expensive), instead of a Buy menu.
- `/notifications`: each notification is a row with its status and a Set up / Change / Fix button beside it.

## 1.42.0 - 2026-12-15

`/help` has a new look.

### Changed
- `/help` is one card with five categories (Economy, Stats, Gaming, Server, Bot). Pick one from the menu inside the card to see its commands, grouped by feature. The getting-started steps are at the top of Economy.
- TFT commands now show in `/help`.

## 1.41.0 - 2026-12-15

The daily leaderboards stay usable, and every tabbed screen looks the same.

### Changed
- The daily leaderboard posts (server boards, Valorant and TFT) keep their buttons for good: switch boards and turn pages on any day's post, even after the bot restarts. Each page shows the board as it is now.
- Tabs on `/stats`, `/valorant stats`, `/tft stats` and the other tabbed screens look the same: the open tab is blue, the others grey.

## 1.40.0 - 2026-12-15

Forms show what you can afford, and you can change your bet without retyping the command.

### New
- **Change bet** under every `/roll`, `/slots` and `/blackjack` result: type a new amount (`5k`, `50%`, `all`) and play again with it.

### Changed
- The `/bank` **Deposit** and **Withdraw** forms show your wallet, your bank and how much space your bank has left.
- The **Join heist** form shows the crew, the pot and the escape chance so far, and your wallet.
- The lottery **Buy…** form shows how many more tickets you can buy today and how many you can afford.

## 1.39.1 - 2026-12-14

The TFT place chart is easier to count.

### Fixed
- **Every place** on `/tft stats` (and on a comp's page) shows a box for each game: ⬜ for the games at that place, ⬛ for the rest of the row, then the count. With more than 10 games at one place, the boxes are scaled to fit.

## 1.39.0 - 2026-12-14

A TFT leaderboard.

### New
- `/tft leaderboard`: everyone looked up with `/tft stats`, ranked by tier, division and LP. Ranks refresh every 6 hours.
- The **TFT leaderboard** is posted every night in the Daily leaderboards channel. Turn it off in `/notifications` → Daily leaderboards if your server doesn't play TFT.

## 1.38.0 - 2026-12-14

TFT stats: your comps and your units.

### New
- **Comps** tab on `/tft stats`: every comp you played (its two biggest traits), with games, average place, top 4 rate and first places. Pick one to see its core units with their items, and its games.
- **Units** tab: your most played units with their average place, how often you 3-starred them and the items you built on them.

### Changed
- The Overview's **Best comp** counts boards with the same two biggest traits as one comp, whatever their size.

## 1.37.0 - 2026-12-14

TFT stats: placements, your best comp, and every game's board.

### New
- `/tft stats name tag`: rank and LP, average place, top 4 rate, first places, every place, your last 10 games and your best comp. Pick a queue (Ranked by default) and a region (NA by default).
- The Matches tab lists your recent games; pick one to see the whole lobby: each player's place, level, traits, units with stars and items, and augments.

## 1.36.0 - 2026-12-14

A tidier `/notifications`, and choose which nightly leaderboard posts your server gets.

### New
- **Daily leaderboards** has the same kind of menu: choose which of the nightly posts your server gets (server leaderboards, the Valorant leaderboard, the lottery draw). Servers that don't choose keep all three.

### Changed
- `/notifications` opens on an overview: one line per notification saying where it posts, and a button for each (green when it's on, red when its channel was deleted).
- Each notification has its own page: **Connect here** (or **Move here**), **Disconnect**, a channel picker to post somewhere else, and **Example**. No more choosing the notification in one menu and its channel in another.
- The mod log's page has its event menu (joins, leaves, bans, mutes, edits, deletes, role changes) right there: tick the ones to post.

## 1.35.0 - 2026-12-14

Choose which events the mod log posts, and the mod log works in threads.

### New
- **⚙️ Mod log events** on the `/notifications` panel: choose which events the mod log posts (joins, leaves, bans and unbans, mutes and unmutes, edited messages, deleted messages, role changes). A server that never chooses keeps getting all of them, and the panel's **Mod log** line shows what it posts.

### Fixed
- A mod log or daily leaderboard connected to a thread now posts there, and reopens the thread if it was archived.
- The `/notifications` panel no longer says a channel was deleted when it's an archived thread.

## 1.34.1 - 2026-12-14

Role logs say who made the change and show the role's current name.

### Fixed
- **Role created**, **Role updated** and **Role deleted** in the mod log now say who did it (the bot needs **View Audit Log**). Created and updated roles show as a mention, so a role made as "new role" and renamed right after shows its real name.

## 1.34.0 - 2026-12-14

`/valorant stats` says which games each map's and agent's round stats come from.

### Changed
- While older games are still downloading, each map and agent line, and the **Rounds** and **Top guns** sections, say which games their sides and round stats come from, e.g. "(from 3 of 5 games)".

## 1.33.0 - 2026-12-14

Clearer gun lines on the `/valorant stats` Weapons tab.

### Changed
- The Weapons tab now says "main gun in 12 rounds" instead of "held 12 rounds": the rounds you started with that gun in hand, and how many of them your team won.

## 1.32.0 - 2026-12-14

`/valorant stats` scoreboards show each team's average rank and parties, and your own game stats.

### New
- Scoreboards (the **Last game** tab and any game picked on **Matches**) show each team's average rank and party sizes next to its score, e.g. "Avg Gold 3 • Party 3+2".
- Under the scoreboard, a **Your game** section: first bloods and deaths, sides, pistols, KAST, clutches, multi-kills, plants and defuses, and buy rounds for that game.

## 1.31.0 - 2026-12-13

Clearer trade stats in `/valorant stats`.

### Changed
- Trades now read both ways with a count and a share: "Teammates traded your death 220 times (22%)" and "You traded a teammate's death 207 times (22% of your kills)".

## 1.30.0 - 2026-12-13

`/valorant stats` shows trades, buy rounds, spike sites and rounds lost after dying first.

### New
- Openers: how often you lose the round after dying first, how often your deaths get traded, and your trade kills.
- Rounds: your round win rate on eco, force-buy and full-buy rounds.
- Each map's page has a **Spike** section: rounds won after planting on each site, and retakes when the other team plants.
- These come from round-by-round data the bot is still adding to older games, so for a while they may say which games they cover.

## 1.29.0 - 2026-12-13

`/valorant stats` shows MVPs, streaks, who you queue with and how your lobbies are ranked.

### New
- Placement on every map and agent: the Maps and Agents tabs and each map's or agent's page show your average lobby placement, and the pages your MVP count.
- The Overview's Openers show how often you were MVP (#1 in the lobby) and in the top 3.
- Your longest win and loss streaks in the period, under Last 10.
- A **Party & lobby** section: your record solo and with a party, the three people you've queued with most (3+ games) and your record with them, and the average rank of you, your teammates and your enemies.

## 1.28.0 - 2026-12-13

`/valorant stats` shows your most-played map and agent.

### New
- The `/valorant stats` Overview has a **Most played** section above **Best**: the map and agent you've played most, with how many games and your record on them.

## 1.27.0 - 2026-12-13

The Valorant rank line no longer shows a separate act win count.

### Removed
- `/valorant stats` and `/valorant mmr` no longer show "This act …W in … games" under your rank. It came from Riot's act total, which could disagree with the record from your loaded games below it.

## 1.26.0 - 2026-12-11

`/emote delete` lists every emoji and lets you delete several in a row.

### Changed
- `/emote delete` without a name shows the emojis on each page with their names, next to the menu.
- After you delete an emoji, the panel goes back to the list so you can delete another; it shows what you've deleted so far. Press Done to close it.

## 1.25.0 - 2026-12-11

Valorant MMR shows your last 8 hours by default.

### Changed
- `/valorant mmr` looks at the last 8 hours unless you pick another `time`, so it shows tonight's games. "Last 8 hours" is also a `time` choice on `/valorant stats`.
- With no ranked games in the period, `/valorant mmr` suggests picking a longer `time`.

## 1.24.0 - 2026-12-11

Open the full scoreboard of any game in your Valorant match history.

### New
- `/valorant stats` Matches tab: pick any game on the page from the menu to see its full scoreboard, like Last game. The Matches button takes you back to the list.

## 1.23.0 - 2026-12-11

Valorant stats show wins and losses for the best map and agent, and say when a player hasn't played this act.

### Changed
- `/valorant stats`: the ⭐ Best map and agent are on their own lines, each with its wins, losses and win rate (e.g. **5W-2L** (71%)).
- `/valorant stats` for someone with no games in the current act still shows their last act, and now says so, with the date of their last game.

## 1.22.0 - 2026-12-11

Valorant stats by map, agent and gun, plus round stats like KAST and clutches.

### New
- `/valorant stats` has **Maps**, **Agents** and **Weapons** tabs: your record, K/D/A per game, ACS, attack and defense win rates and first bloods on every map and agent, and kills and win rate for every gun.
- Pick a map to see how each of your agents does on it and your top guns there, or pick an agent to see its record on each map.
- The overview now shows round stats: attack and defense win rates, pistol rounds, KAST, clutches, 3Ks, 4Ks, aces, plants and defuses.
- First bloods and first deaths per game, and how often you win the round after getting the first kill.

### Changed
- The overview shows your best map and agent in one line instead of the Top agents and Maps lists; every map and agent is in the new tabs.

## 1.21.0 - 2026-12-11

Clearer Valorant stats: an RR chart, peak rank and per-game averages.

### New
- `/valorant mmr` draws a chart of your RR after each game, with rank lines and game numbers, and shows your average RR per win and per loss.
- Your rank now shows your peak rank, this act's wins and games, the RR you need to rank up, and your leaderboard place once you're Immortal or higher.
- `/valorant stats` shows your last 10 games as 🟩🟥⬜ and your damage delta (DDΔ: damage dealt minus damage taken, per round).
- You no longer need to pick a region: the bot finds each player's own.

### Changed
- `/valorant stats` averages now say what they're per: kills, deaths and assists per game; ACS, ADR and DDΔ per round; headshots on their own line.

### Fixed
- The RR change over a period left out the first game when there were no earlier games.
- Players outside North America could drop off the Valorant leaderboard when ranks refreshed.

## 1.20.0 - 2026-12-11

A profile card for every player.

### New
- 👤 `/profile` shows anyone's card in one place: when they joined Discord and the server,
  their money, mining and fishing levels, daily streak, every leaderboard they're in the
  top 10 of, their titles and their roles.

### Fixed
- 📊 The mining and fishing bars in `/stats` show progress through your current level,
  instead of looking almost full right after a level-up.

## 1.19.0 - 2026-12-11

Mutes show up in the mod log.

### New
- 🔇 Mutes and unmutes are posted to the mod log, whether they came from `/mute`, `/unmute`
  or Discord's own Timeout, with who did it, why and until when. Give the bot **View Audit
  Log** to see who did it.

## 1.18.0 - 2026-12-11

The version number, wherever you look.

### Changed
- 🔖 `/help`, `/ping` and `/patchnotes` show which version of Butterbot is running.

## 1.17.0 - 2026-12-11

Version numbers, and patch notes that post themselves.

### New
- 🔢 Updates now have version numbers, and each one is posted here automatically.
- 📜 `/patchnotes` lists every version with a one-line summary: pick one to read the whole
  patch.

## 1.16.1 - 2026-12-11

Errors and level-ups stay private.

### Fixed
- 🔒 Error messages are always private, including the ones that sometimes showed to the whole
  channel after a slow command.
- 🔒 Level-ups from `/mine` and `/fish` show only to you; they were showing to everyone.
- 💸 Playing again without enough money keeps your last result on screen and tells you
  privately why.

## 1.16.0 - 2026-12-11

Your own time zone everywhere, and your best daily streak.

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

Nightly backups, and clearer mod permissions.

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

Friendlier "not yours" messages and sturdier nightly jobs.

### Fixed
- 🙅 Pressing someone else's panel tells you it isn't yours and which command opens your own,
  instead of "This interaction failed".
- 🌙 Nightly jobs (interest, the lottery draw, leaderboards) keep running after a one-off
  error.

## 1.14.0 - 2026-12-10

A live public lottery panel, and lottery stats.

### New
- 🎟️ `/lottery` shows a **public** panel: the jackpot, tickets in tonight's draw, every
  purchase as it happens (without names) and the latest jackpot winners. Buy tickets or use
  free ones right from the panel.
- 📊 A **Lottery** page in `/stats`, and a **Lottery winnings** leaderboard. **Gambling
  profit** now counts the lottery.
- 📋 `/notifications` shows an example of what each notification posts.

## 1.13.0 - 2026-12-10

The daily jackpot lottery, titles and a better bank.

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

A steal panel, How to play buttons and help for new players.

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

One panel for notifications, one for your bank.

### New
- 📋 `/notifications` panel for mods: every notification, what it does and where it posts,
  each turned on or off with a button. It replaces `/channel set`, `remove` and `list`.
- 🏦 `/bank` panel: your wallet, bank and tonight's interest, with Deposit and Withdraw
  buttons that take `5k`, `50%` or `all`. It replaces the separate bank commands.

### Changed
- 🔒 The bot checks it can post in a channel before saving it, and warns if the mod log is
  visible to everyone.

## 1.10.0 - 2026-12-10

Streaks, records and new leaderboards.

### New
- 🔥 Game results show your win or loss streak and how your session is going, and celebrate a
  new biggest win or longest streak.
- 🏆 A **Records** page in `/stats`: biggest win and loss, best streaks, total wagered,
  favourite game and your last 7 days. `/stats` shows heist and steal stats too.
- 📊 New leaderboards: **Gambling profit**, **Biggest win** and **Longest win streak**.

## 1.9.0 - 2026-12-10

Easier bets, and the bot stays online around the clock.

### New
- 🖥️ Butterbot runs around the clock on its own server.

### Changed
- 🎲 `/roll`, `/slots` and `/blackjack` don't need an amount: leave it empty to bet the same
  as last time. Type amounts your way (`5000`, `5k`, `2.5m`, `50%`, `half`, `all`), with
  suggestions as you type. Heist bets take `5k` and `2.5m` too.
- 🤫 Bet errors like "not enough money" are only shown to you.

## 1.8.0 - 2026-12-10

Embeds everywhere, and a fuller /bot-stats.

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

Valorant stats for the whole act.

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

A new shop, and easier stats and leaderboards.

### New
- 🛒 New shop: pick a category, see what you own, can afford or haven't unlocked, and buy
  from the menu. Tools come with an **Equip now** button.
- 🛠️ `/equip` with no name shows your tools to pick from.

### Changed
- 📊 `/stats` has Games and Work buttons, `/leaderboard` has a menu to switch boards, and the
  daily leaderboard is a single post with a board picker.
- ⏮️ Long lists get First and Last buttons.

## 1.5.0 - 2026-12-10

Daily rewards, work levels and tools rebalanced.

### Changed
- 📅 `/daily` pays 2,000 plus 1,000 per streak day, up to 32,000 at 30 days. Claim every day
  to keep your streak; you get a reminder a few hours before it breaks.
- ⛏️ Mining and fishing have a new level curve up to level 70, with 2% more pay per level.
  Tools give +25% to +400% and cost much less.
- 🧪 XP boosts are cheaper and last an hour.

### Fixed
- 🎣 The Stone Fishing Rod gives the +50% it promises.

## 1.4.0 - 2026-12-10

Fair games: casino blackjack, a new slots paytable, fairer heists and steals.

### Changed
- 🃏 Blackjack plays by casino rules: the dealer checks for blackjack and stands on hard 17,
  a 21 after a split pays even money, and running out of time stands your hands.
- 🎰 Slots pays the better of a line or a fruit combo, with a new paytable where every prize
  can hit. Tap **Paytable** for the odds.
- 💰 Heists: each crew member betting 1,000 or more adds 4% escape chance, up to 48%.
- 🕵️ Steal succeeds 40–60% of the time depending on the target's wealth. Getting caught
  costs 1.5× what you tried to take, and the most you can take is 250k.

## 1.3.0 - 2026-12-10

Valorant and movie commands grouped, and /mute fixed.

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

Commands grouped, and OSRS removed.

### Changed
- 🗂️ Related commands are grouped: `/bank balance`, `/bank deposit`, `/bank withdraw`,
  `/steal user`, `/steal status`, `/channel set`, `/emote steal` and more.

### Removed
- 🪓 The OSRS price, flip and decant commands, and their alerts.

## 1.1.0 - 2026-12-10

A /help menu, and one look for every message.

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

OSRS flips and alerts, and richer Valorant stats.

### New
- 💹 OSRS margin and flip finders, with alerts for items below their average price.
- 🎯 `/valorant stats` shows more detail, including each player's rank.

### Fixed
- 🕵️ Stealing no longer fails with a transaction error.

## 0.7.0 - 2025-09-19

OSRS prices, and commands in DMs.

### New
- 🪓 OSRS price checks and decanting.
- 💬 Most commands work in DMs.

## 0.6.0 - 2025-07-24

Reminders, nightly leaderboards and a mod log.

### New
- ⏰ `/remindme`, with a list and delete.
- 🏆 Leaderboards posted to a channel every night at midnight.
- 📝 A mod log channel for member and role changes.
- 🔔 A reminder before your daily streak runs out.

### Changed
- 🎮 Steam game posts reuse earlier notes.

## 0.5.0 - 2025-06-22

Emote stealing and patch notes.

### New
- 😀 Steal an emote from another server.
- 🛠️ Patch notes.

### Changed
- 🕵️ Stealing was rebalanced.

## 0.4.0 - 2025-05-23

Valorant leaderboard, movies and an AI chat.

### New
- 🎯 A Valorant leaderboard.
- 🎬 Movie lists with more details.
- 🤖 An AI chat that replies when mentioned.
- 🔨 Tools that break, and stealing buffs.

## 0.3.0 - 2025-05-09

Give, heists and Valorant MMR history.

### New
- 💸 `/give` money to another player.
- 🦹 Heists with friends.
- 🎯 Valorant MMR history.
- 🧪 Buffs in the shop for mining and fishing.

### Changed
- 🧩 Mining and fishing ask for a colour captcha now and then, and level up 25% faster.

## 0.2.0 - 2025-05-04

Blackjack, dailies, stealing and the shop.

### New
- 🃏 Blackjack.
- 📅 `/daily` rewards.
- 🕵️ Stealing from other players.
- 🛒 A shop and inventory.

### Changed
- ⏱️ Mining and fishing have cooldowns.

## 0.1.0 - 2025-04-30

The first Butterbot: mining, fishing, the bank and dice.

### New
- ⛏️ Mining and fishing, with XP.
- 🏦 A bank to deposit and withdraw.
- 🎲 `/roll` and `/slots`.
- 📊 Game stats.
