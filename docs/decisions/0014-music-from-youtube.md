# 0014: Music plays from YouTube through yt-dlp and ffmpeg, inside the bot

## Context

The owner wanted `/play` with a song name or a YouTube or Spotify link, and a player
panel (pause, skip, volume, queue, timer, who queued each song). Discord voice needs
PyNaCl and, since March 2026, Discord's end-to-end encrypted voice (DAVE, the `davey`
package). Spotify can't be streamed at all, and YouTube's terms don't allow streaming
its audio outside its player; the big music bots (Groovy, Rythm) shut down over it in
2021. YouTube also blocks many datacenter servers ("Sign in to confirm you're not a
bot").

## Options

- **A. yt-dlp and ffmpeg inside the bot.** yt-dlp finds the song and its audio link,
  ffmpeg turns it into what Discord voice takes. Three new packages (`yt-dlp`, `PyNaCl`,
  `davey`) and `ffmpeg` on the server. Works only while YouTube lets the server in, and
  yt-dlp needs updating when YouTube changes.
- **B. Lavalink**, the separate Java audio server most big bots use: 300-500 MB of
  memory, which a 1 GB server running the bot can't spare. Same YouTube problems.
- **C. Discord's Watch Together activity:** YouTube's own player in the voice channel.
  Allowed and free to run, but no panel of our own.

## Choice

A, chosen by the owner after a test on the server (2026-12-29): a search from the
Oracle server worked with no cookies or JavaScript runtime, YouTube served Opus audio,
re-encoding took about 5% of one core while playing (1% copying as is), and ffmpeg
peaked at about 60 MB.

## Why

- It's the only option with the panel the owner asked for that fits the server.
- yt-dlp runs in a thread, at most 2 lookups at once, imported only when music is first
  used. A song's audio link expires after a few hours, so it's fetched right before the
  song plays, never when queued.
- Limits keep the load small: 50 songs queued, 10 per person, songs up to 15 minutes,
  and the bot leaves after 3 quiet minutes.

Revisit if YouTube blocks the server for good (then C, or a home-network proxy), or if
several servers playing at once is too much for the CPU.

## Update (2026-12-29): SoundCloud when YouTube refuses

On the first server test YouTube played one song, then refused the next with "Sign in to
confirm you're not a bot": it blocks the Oracle server's address on and off.

- **PO tokens** (the bgutil add-on, run on Deno) were tried on the server and didn't help:
  YouTube refused before a token was used. Its docs say a token doesn't get past a block
  on the server's address.
- **Cookies** from a spare YouTube account would sign the bot in. The code is there
  (`YOUTUBE_COOKIES` in `.env` names a cookies file kept outside the repo; `*cookies*.txt`
  is in `.gitignore` too), but the owner chose not to set one up for now: it goes further
  against YouTube's terms and YouTube can ban that account.
- **Chosen for now: SoundCloud.** A search YouTube refuses is looked up on SoundCloud
  (yt-dlp reads it too, no key). Its top 5 results are tried, past tracks locked by
  their label (DRM), 30-second previews and anything over 15 minutes; the panel says
  "from SoundCloud" and links there. Its catalogue is thinner: big labels' songs are
  often only a re-upload, a remix or nothing. A pasted YouTube link can't fall back, so
  the player is asked to type the song's name.

## Update (2026-12-30): davey stays below 0.2

With davey 0.2.x the bot sent audio (about 60 packets a second) that nobody heard: davey
0.2 moved key setup into `prepare_transition`, which discord.py 2.7.1 never calls
(discord.py issue #10557; the fix is PR #10548). `davey==0.1.7` is pinned, as discord.py's
maintainers advise, until a discord.py release includes that PR. 0.1.7 misses 0.2.2's
fixes for crashes on malformed MLS messages from the voice server.

## Update (2026-12-30): SoundCloud first, picked from a list

YouTube refused nearly every song in testing, while its search results still came
through. The owner chose SoundCloud first and YouTube second, with the exact name of
what plays: `/play <name>` shows a private list (`SongPicker`) of up to 5 SoundCloud
results checked playable, or YouTube's when SoundCloud has none (those may still be
refused when they start). A pick queues exactly that song; there's no matching one
site's title on the other. Links (SoundCloud or YouTube) skip the list. Lavalink was
asked about again: it needs 300-500 MB that a 1 GB server can't spare, and its YouTube
source is blocked the same way.
