# 0007: Nightly posts are V2 cards

## Context

Decision 0005 moved the bot's screens to Components V2, but the nightly posts (server
leaderboards, the Valorant and TFT boards, the lottery draw and the interest post) were
still embeds, so they looked unlike the commands that show the same boards. The owner
also wanted an "updated at" time on the Valorant and TFT boards, which an embed footer
can't show (Discord timestamps don't render there). The posts are sent by
`channels.broadcast` and their buttons (`core.pagination`'s lasting items) must keep
working after a restart and on old posts, so the change crosses features.

## Options

1. **Native cards in one go:** `broadcast` sends a V2 card; each feature builds its post
   as a card from the same pieces as its command screen; lasting pages render a card,
   and an old embed post becomes the card on its first click. One larger change; no
   second rewrite.
2. **Bridge first, native later:** wrap today's embeds in a card with
   `layout.from_embed`, then rebuild each feature's post in its own PR. Smaller steps,
   but more PRs, and the posts stay embeds underneath for a while.
3. **Bridge only:** wrap the embeds and stop. Cheapest; goes against "a new screen builds
   its items directly", and "updated at" would still need separate work.

## Choice

Option 1 (owner, 2026-12-19). Patch notes stay embeds for now: not nightly, and not part
of this change.

- `layout.Post(*items)`: a public card for good. No owner or timer, only lasting items
  or links to press (it refuses anything else), so one copy can go to every server.
- `layout.lasting_list(...)` builds a plain list board's page as a Post;
  `pagination.lasting_nav(...)` gives any board its lasting Previous/Next row.
- A lasting renderer returns a LayoutView; `show_lasting` edits with `embed=None` and
  `content=None`, so a pre-V2 post turns into the card when clicked.
- `channels.broadcast` takes a card (`Post` or `Still`) or an embed.
- The `/notifications` examples can be cards; each card goes in its own message (a V2
  message can't hold embeds).

## Why

The posts and the commands now share their text builders, so they can't drift apart,
and the V2 footnote can show Discord timestamps ("Ranks updated 2 hours ago"). Revisit
if Discord changes how V2 messages can be edited, or if patch notes move to V2 too.
