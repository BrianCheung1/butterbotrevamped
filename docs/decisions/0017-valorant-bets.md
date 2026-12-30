# 0017: Pool bets on a Valorant player's next game

## Context

The owner asked for a bet command: the owner or a mod opens a bet on a saved
Valorant player ("will they win?", later kills or deaths over/under), players bet
coins on a side, and the result comes from the game itself. Neither Riot's dev key
nor HenrikDev gives a live game, so the bot only learns of a game once it's over and
in Riot's match list. Bets must survive restarts (a game takes 40 minutes) and pay
each stake exactly once.

## Options

**How a bet pays**

1. **Pool**: the losing side's money is shared by the winners in proportion to their
   stakes. No odds to set; the bot never makes or keeps money.
2. **Fixed 2x**, paid by the bot: simple, but it prints money and can be farmed.
3. **Odds from history** (e.g. 1.9x on a line at the median): closer to a bookie, more
   to tune, still prints money.

**Where bets live**

1. **A new `bets` feature with two tables** (`bets`, `bet_stakes`): its own cog,
   command group (`/bet valorant`, room for `/bet tft`) and settle job; it reads games
   through the Valorant feature's service (`bot.valorant.game_after`), which keeps the
   one HenrikDev client and its rate limit.
2. **Inside the Valorant feature** as `/valorant bet`: one cog, but it's already the
   biggest, and money code would sit in it.
3. **Reuse `open_bets`**: those are refunded at every startup, which is wrong for a
   bet that waits through a restart.

## Choice

Pool payout, any saved player, a new `bets` feature (owner, 2026-12-30).

## Why

The pool keeps the economy's money where it was. A game is found from the player's
Riot match list (about 4 requests every 2 minutes per waiting bet, against 45 a
minute): the first game that started after the bet opened, or up to 5 minutes before
(a mod opens it in agent select). A mod with money on a bet can't cancel or settle it, and settling by hand unlocks 45 minutes after betting closes, once the game should be over. Its start time gives back any stake placed after
the game began, so the score can't be bet on. A remake, a draw or no game within 3
hours gives everything back; mods can cancel or settle by hand. The player can't be
told apart unless they linked their Riot account with `/link`; then they may only bet
on themselves to win, so no one profits from throwing. Revisit if HenrikDev adds live
games (betting could then close at the real start).
