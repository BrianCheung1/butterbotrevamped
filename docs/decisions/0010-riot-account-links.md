# 0010: Linking Discord users to Riot accounts

## Context

`/valorant stats`, `/valorant mmr` and `/tft stats` are the bot's most used
commands, and each needs a Riot name and tag typed every time. A link from a
Discord user to their Riot account lets them leave it out, lets others open
their stats from `/profile` or a right-click, and is what game-ended alerts
would need later. It needs a new table, and it crosses features (Valorant,
TFT, `/profile`, `/player`).

Riot can prove someone owns an account only through Riot Sign On, which needs
an approved production key; HenrikDev's API has no ownership check at all.

## Options

1. **One unverified link per Discord user, for both games:** `/link name tag`,
   checked against each game's API (which also saves the player to its
   leaderboard). Anyone could link any account, but a link only changes what
   their own commands show by default.
2. **A link per game:** for people whose TFT account differs. Twice the
   commands for something few need.
3. **Verified links** (Riot Sign On, or "equip this player card"): needs a
   production key, or a game played after equipping the card; too slow for
   what a link does.

## Choice

Option 1 (owner, 2026-12-24), worked through question by question:

- One account each; linking again replaces it. Two people may link the same one.
- `riot_links` holds the Riot ID as Riot writes it, and each game's own puuid
  and region (Valorant's and TFT's ids differ). A renamed account is followed:
  a linked lookup Riot no longer knows asks for the account by puuid and tries
  its new Riot ID, and every linked lookup keeps the stored Riot ID current.
- `name` and `tag` are optional on the three commands. Leaving both out shows
  your link; with no link, or half a Riot ID typed, a form asks for it (filled
  with what was typed) with a "Save as my account" box, ticked when you have no
  link. No private hints and no tips on cards. *Changed 2027-01-01 (owner):*
  `/valorant stats`, `/valorant mmr` and `/tft stats` no longer open a form. They
  answer with a private "Which Riot account?" card: type the name and tag in the
  command, or `/link` yours, with examples. The form, and its "Save as my
  account" box, are gone.
- Unlink only removes the link: leaderboard spots and saved games stay, and the
  leaderboard clean-up commands don't unlink.
- Links are visible: a "Valorant stats" right-click (Discord's fifth and last
  member menu) and `/profile` (ranks from the saved leaderboards, with lasting
  Valorant stats and TFT stats buttons that open a new card from whoever
  pressed). No `member` option on the commands.
- `/player` sets or clears anyone's link, logged and undoable.
- The games plug in: `features/riot` never imports Valorant or TFT; each
  registers how it finds an account and opens a linked player's stats
  (`LinkService.register`).

## Why

It removes the typing from the most used commands at no extra API cost per
lookup, and a wrong link can only mislead its own maker. Revisit if Riot grants
a production key (verified links through Riot Sign On), or if links start
deciding something that matters (rewards, alerts posted about someone).
