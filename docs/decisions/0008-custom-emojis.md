# 0008: The bot's own emojis, from images in the repo

## Context

The owner wanted Valorant cards to show agents, ranks and guns as icons instead of
names alone (and the π game marker as an icon). Discord shows custom emojis inline in
card text and on menu options, and a bot can own up to 2,000 "application" emojis that
work in every server and DM. The images come from Riot's game art, served free by the
community site valorant-api.com. Uploading and looking up emojis is shared code any
feature can use, and the image source is a new outside dependency.

## Options

1. **Images in the repo, uploaded at startup:** a one-off script
   (`tools/valorant_emojis.py`) downloads and sizes the icons into
   `features/valorant/emojis/`; `core.app_emojis.load` uploads the missing ones when
   the bot starts and `get(name)` finds them. The bot never needs the site to run;
   new agents mean running the script again and committing the images.
2. **Fetched live from valorant-api.com at startup:** always current, but if the site
   is down or changes its format, the icons break or the startup slows.
3. **Server emojis instead of the bot's own:** uses each server's limited slots (50-250)
   and only shows in that server.

## Choice

Option 1 (owner, 2026-12-23): agents, ranks and guns, each gun as a single emoji
(spreading a gun across several emojis was previewed and not picked).

- `core.app_emojis`: `load(bot, folder)`, `get(name)` ("" until loaded, so the name
  still reads), `labelled(icon, text)`, `as_emoji(icon)` for menu options and buttons.
- Names: `agent_<name>`, `rank_<API tier>` (Diamond 2 is `rank_19`), `gun_<name>`, `pi`.
- Code never writes an emoji by id (`tests/test_architecture.py` checks): ids differ
  between bots and change on re-upload.

## Why

The icons stay working whatever happens to the outside site, and adding one is a
script run and a commit. Revisit if Riot's fan content rules change, or if the bot
needs icons that change too often to commit (TFT champions change every set).
