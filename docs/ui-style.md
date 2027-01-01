# How screens look

House rules for every Butterbot screen (Components V2 cards, decision 0005). CLAUDE.md says
how to build a screen; this file says how it should look. Check a new or changed screen
against it, on a phone-width window as well as desktop.

## The card

- **One card per message.** Everything the screen shows sits inside it; only tabs, Refresh
  and Previous/Next go under it.
- **The top of every screen** is the same shape: one heading naming the subject (the
  player, the board, the game), a small grey line saying which page this is, then 2-3
  headline facts, all beside the thumbnail (`layout.top`):

  ```
  ## 📊 butter                        [avatar]
  -# Games
  **186** played • 52% won • Net **+$12.4K**
  ```

  No second `##` lower down; a part of the card gets a bold label (`**🎲 Played**`).
- **A thumbnail beside the heading** when the screen is about one thing that has a picture:
  a player's avatar or card, a rank emblem, an agent. Not on lists of many people.
- **Small grey text (`-#`)** for the page line under the heading and for footnotes only:
  data coverage ("Counting from ..."), page numbers, "Updated 2 minutes ago". A footnote
  is one line at the very bottom of the card, never in the middle. Never for something
  the player came to read.
- **Card color says the outcome, not the feature** (`embeds.Color`): blue for information,
  green done or won, red refused or lost, orange waiting or careful. Don't invent new colors.

## Lines

- **One fact per line**: `Label • value • context`, three parts at most, so a line doesn't
  wrap on a phone. A fourth part goes on its own line.
- **`•` between facts.** `—` only between a name and what it is (`Pickaxes — +25% mining pay`).
- **Bold the value that matters**, not the label: `Rank • **Gold 2** • 45 RR`.
- **Icons go before the name, never instead of it** (`labelled(icon, text)`): app emojis may
  be missing until loaded, and a line must still read without them.
- Numbers use the `embeds` formats (money, `plural`, `record`, places); times are Discord
  timestamps.
- **Inline code only for something worth copying**: tapping it on a phone copies it (a
  Discord id on `/player`). Not for decoration, and not for names in headings.

## Numbers

- **Pills for the values a player looks for**: rank, RR, records, a game's line
  (`embeds.pill`: `Diamond 1` `83 RR`). Not for whole sentences.
- **Several things with the same numbers make a table; one thing makes lines.** Roll,
  Slots and Blackjack each with played, won and net is a table; a page about one
  thing (biggest win, streaks) stays as `Label • value` lines. Facts that are only about
  one row (an XP bar, a tool) go on a line under the table.
- **Tables for numbers that compare** (several stats side by side, a list of games, a
  scoreboard): `embeds.table`, columns lined up, numbers on the right. Keep every row
  within `embeds.TABLE_WIDTH` (30 characters): Discord wraps a longer code line instead of
  scrolling it, and a thread panel fits about 30 (measured: 440px fits 35, 400px 30,
  360px 25). Cut long names, drop a column, or move it under the table. `table` closes
  its gaps to one space when a row is too wide.
- **Never put a table beside the picture**: text next to a thumbnail gets about two thirds
  of the width, so the table wraps on a phone. Put it in the page's body, under the top.
- **A table that needs an icon per row is `embeds.icon_rows`** (agents, the Matches tab, a
  scoreboard): each row is its own monospace box after its icon, so the columns still line
  up. No colours there; same width limit. Maps, with no icons, stay a code block.
- **A player's name never goes in a leaderboard row's box**: the box holds only the short
  columns (place, `embeds.short_rank`, numbers), and the full `name#tag` follows it as
  plain text (`embeds.player_name`, passed as `after`), which isn't fixed-width and so
  never needs cutting. Players need the whole name and tag to find themselves.
- **Colour in a table only repeats what the text says** (W green, L red, your row yellow):
  phones may show the table in one colour.
- Inside pills and tables there are no custom emojis, bold or Discord timestamps: put
  icons and times outside them.

## Sections

- **Put a divider wherever the topic changes**: rank, then performance, then Games pied.
  Lines about the same thing stay together, without dividers between them.
- **About 15 lines per card at most.** Past that, split the screen into tabs (by topic) or
  pages (a list). A player should never have to scroll past one card.
- A section with a button beside it (`layout.section`) is for an action on that one line
  (View, Remove). Not for decoration.

## Controls

| Use | For | Where |
| --- | --- | --- |
| Buttons | an action, or switching between up to 5 views (tabs, This act / All time) | tabs and Refresh under the card; a switch that changes the card's content inside it |
| Dropdown | picking one thing from a longer list (agents, acts, players, matches) | inside the card, under what it changes |
| Multi-select dropdown | ticking several things in a message (the remove checklists) | inside the card, with a Remove button |
| Radio buttons, checkboxes, text boxes | settings and amounts | forms (modals) only; Discord doesn't allow them in messages |
| Right-click menu | an action on a member or message (View profile, Give money) | Apps menu |
| Link button (`layout.button(label, url=...)`) | opening a page: Tracker.gg, IMDb, the invite, a message to jump to | beside Refresh under the card, or beside its line (`layout.section`) |

At most 2 rows of buttons under a card. Past 5 views, pick them in a dropdown inside the
card (`/valorant leaderboard`'s "Pick a board", `/leaderboard`); keep buttons for actions
(Refresh, links) and two-way switches (This act / All time, pages).

- The open tab stays blue and can't be pressed; the others are grey (`tab_button`).
- A link the player is meant to open is a link button, not a `[link](url)` in the text:
  bigger to tap, and it never stops working. Links stay in the text only in lists of
  many rows (the movie board's Full list) and owner-only posts.
- Green and red buttons only for a choice with consequences (Confirm, Cancel, Remove).
- Buttons say what happens (`Refresh`, `Remove 3`), one or two words.
- A screen nobody can use any more greys out; it never just stops answering.

## Pictures

- **Thumbnail:** the subject of the screen (see "The card").
- **Large image (media gallery):** only when the picture is the point (a map, a movie
  poster, an emote being copied). Never as a banner.
- **App emojis inline:** ranks, agents, guns, π. One per line at the start, not sprinkled
  through the text.
- **Alt text on every picture**: `layout.picture(url, alt)` or `layout.top(body, url,
  alt)`, never `discord.ui.Thumbnail` directly (a test checks). Say what it shows:
  "butter's avatar", "Diamond 1 emblem".
- **No drawn image cards for stats** (a PNG of the numbers, like some Valorant bots make):
  a screen reader can't read them, nothing can be copied, they're slow to draw, and
  their text gets tiny on a phone. Stats are always text; a picture only adds to it.

## Discord's limits

- One message holds at most **40 components** (every text, divider, button and menu
  counts, inside cards too) and **4000 characters of text** across all of them.
  A long list goes in pages or a menu, never a section per row.
- A thumbnail only fits beside text at the top of a section; a card can't hold another
  card; a row holds 5 buttons or one menu.
- Discord's collapsible block (a labelled part that opens on a tap) would suit long
  details, but discord.py 2.7.1 can't send it yet: use a menu until it can.
- Older Discord apps don't show V2 cards at all; nothing to do about it, but it's why a
  screen never relies on an embed sent next to a card (Discord refuses that anyway).

Where these come from: Discord's component reference
(https://docs.discord.com/developers/components/reference), PluralKit's move to V2
(https://pluralkit.me/posts/2025-09-08-components-v2/), Dank Memer's dev blog
(https://dankmemer.lol/blogs/pixel-progression-28) and Discord's own feedback threads on
code blocks and embeds on phones (checked 2026-12-24).

## Errors and results

- An error goes through `replies.refuse` (private) and says what to do next.
- A result on a panel is one `Notice` line in its card, not a new message.
- A one-off command reply (/fish, /daily, /give, /steal, a purchase) stays an embed
  (decision 0005), built like a card: the result in the description, a small
  `embeds.table` only where numbers add up (catch + bonuses = total), then one
  `embeds.fact(label, value)` line per fact added with `embeds.add_lines` (and
  `add_balance` for the wallet). An embed has no dividers: start each new part with
  `embeds.add_part` (a blank line), like a card's divider (/fish: the pay and wallet,
  then the level and tool). A reply with three or more parts is a `layout.Still` card
  with dividers instead (/daily: the money, the streak, the lottery). Never a field per fact: a field puts its label on one line and
  its value on the next, twice as tall on a phone. Make it with `stamped=False` and no
  `user=`: Discord already shows who used the command and when.
