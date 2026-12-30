# 0017: Pool bets on a Valorant player's next game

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

## Choice

Pool payout, any saved player, a new `bets` feature (owner, 2026-12-30). Results were
first read from the game (option 1), then the owner chose results by hand (option 2,
same day), before it shipped.

## Why

The pool keeps the economy's money where it was. A mod posts the result, so the bet is
always about the game everyone meant; a mod closes betting when the game starts, so no
one bets on the score. A mod with money on a bet can't close, settle or give it back,
so no one settles their own bet. A bet no mod settles within 6 hours is given back, so
money can't stay stuck. The player can't be told apart unless they linked their Riot
account with `/link`; then they may only bet on themselves to win, so no one profits
from throwing. Revisit reading results from the game if mods forget to settle.
