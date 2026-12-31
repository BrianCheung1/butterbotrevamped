# 0017: Pool bets

## Context

The owner asked for a bet command: the owner or a mod opens a bet on a saved
Valorant player ("will they win?", later kills or deaths over/under), and players bet
coins on a side. Bets must survive restarts (a game takes 40 minutes) and pay each
stake exactly once.

## Options

**How a bet pays**

1. **Pool**: the losing side's money is shared by the winners in proportion to their
   stakes. No odds to set; the bot never makes or keeps money.
2. **Fixed 2x**, paid by the bot: simple, but it prints money and can be farmed.
3. **Odds from history** (e.g. 1.9x on a line at the median): closer to a bookie, more
   to tune, still prints money.

**Who posts the result**

1. **The bot, from the game**: Riot's match list shows a game once it's over (neither
   the dev key nor HenrikDev gives live games); the first game started after the bet
   opened settles it, and stakes placed after its start go back. No mod needed, but
   picking the right game is a guess when the bet opened at the wrong moment.
2. **A mod, by hand**: Mod tools on the card (They won, They lost, Close betting, Give
   every stake back). Always the game everyone meant, and works for anything a mod can
   judge; it needs a mod to come back after the game.

**Where bets live**

1. **A new `bets` feature with two tables** (`bets`, `bet_stakes`): its own cog,
   command group (`/bet valorant`, room for `/bet tft`); it reads saved players
   through the Valorant feature's service (`bot.valorant`).
2. **Inside the Valorant feature** as `/valorant bet`: one cog, but it's already the
   biggest, and money code would sit in it.
3. **Reuse `open_bets`**: those are refunded at every startup, which is wrong for a
   bet that waits through a restart.

**What can be bet on, and who opens it**

1. **Win / Lose on a saved Valorant player**, opened by mods.
2. **Anyone's own question with 2-5 answers**, opened by anyone, with the Valorant bet
   as a preset of the same `/bet` command (a `player` option). More to bet on; the
   opener could rig their own bet, so they can't bet on it.
3. **Only the form**: `/bet` opens a form (question, choices starting as Yes / No,
   minutes, 2 if empty; 5 at first); a Valorant game is just a question someone writes.

## Choice

Pool payout, any saved player, a new `bets` feature (owner, 2026-12-30). Results were
first read from the game (option 1), then the owner chose results by hand (option 2,
same day), before it shipped. Then, also before shipping, the owner chose anyone's
own questions under one `/bet` command; bets only, no free polls (Discord's polls
cover those). Last, still before shipping, the owner dropped the player option:
`/bet` is only the form (option 3), so bets no longer read Valorant at all.

## Why

The pool keeps the economy's money where it was. Whoever opened the bet (or a mod)
posts the result and closes betting before the answer can be known. No one with money
on a bet can close, settle or give it back. The opener couldn't bet at first; since
1.113.0 (owner, 2026-12-31) they can, and then only a mod with no money on it manages
and settles it. Each
person has at most 2 bets waiting and a server 10, so it can't be flooded. A bet no one settles within 6 hours is given back, so
money can't stay stuck. With no player option the bot can't tell who a question is
about, so no one is held to one side (the Win-only rule for a linked player went with
it). Revisit reading results from the game if openers forget to settle.
